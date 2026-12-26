"""People who ask for an invitation, and members who write from inside the app.

Anyone on the internet can call this. So it needs the app's own origin (request_guard.py), counts by address, saves with
a function that can only add, and gives nothing back. Names, emails and notes are never written to a log.
"""

import logging
import time
from collections.abc import Callable
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Request
from psycopg_pool import PoolTimeout
from pydantic import AfterValidator, BaseModel, Field

from app.auth import Email
from app.database import Database
from app.errors import AppError
from app.lead_filter import refusal, suspicion
from app.limits import DAY_SECONDS, RecentCounts
from app.mail import LEADS_PER_DAY, Mail, NotEmailed
from app.requests import RequestBody, not_blank, storable
from app.sign_in_limits import client_address, network_of

logger = logging.getLogger(__name__)

PER_ADDRESS = 5
PER_EMAIL = 5
WINDOW_SECONDS = 60 * 60
SUSPECTED_PER_DAY = 10

Region = Literal[
    "Dubai",
    "Abu Dhabi",
    "Sharjah",
    "Ajman",
    "Ras Al Khaimah",
    "Fujairah",
    "Umm Al Quwain",
    "Saudi Arabia",
    "Elsewhere in the GCC",
    "Elsewhere",
]
Marketplace = Literal["Amazon.ae", "Noon", "Amazon.ae and Noon", "Not selling yet"]


def _one_line(value: str) -> str:
    """The name goes into the subject of an email."""
    return " ".join(value.split())


class NewLead(RequestBody):
    name: Annotated[
        str, Field(max_length=100), AfterValidator(storable), AfterValidator(_one_line), AfterValidator(not_blank)
    ]
    email: Email
    region: Region
    marketplace: Marketplace | None = None
    notes: Annotated[str, Field(max_length=2000), AfterValidator(storable)] = ""
    source: str = Field(pattern=r"^[a-z_-]{1,40}$")
    # A field that people do not see. Programs that fill in every field give themselves away.
    website: str = Field(default="", max_length=200)


class LeadReceived(BaseModel):
    """The message went out by email. The same for a repeated one and for one that is dropped."""

    received: Literal[True] = True


class LeadLimits:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._counts = RecentCounts(clock)

    def count(self, address: str, email: str) -> None:
        """Every try counts, also one that is refused later on."""
        self._counts.take(
            {("address", network_of(address)): PER_ADDRESS, ("email", email): PER_EMAIL},
            WINDOW_SECONDS,
            "Too many messages from this connection or email address. Please try again in an hour.",
        )

    def count_for_today(self, suspected: bool) -> None:
        """Suspected junk has a small share of its own, so a wave of it leaves room for real messages."""
        limits = {("day", "all"): LEADS_PER_DAY}
        if suspected:
            limits["day", "suspected"] = SUSPECTED_PER_DAY
        self._counts.take(limits, DAY_SECONDS, "Too many messages today. Please copy yours and try again tomorrow.")


def send_lead(mail: Mail, lead_id: UUID, lead: NewLead, suspected: str | None = None) -> None:
    """`suspected` says why it may be junk. The email avoids that word, because Gmail then files it as spam."""
    lines = [
        *(
            [f"Please look at this one first, because {suspected}. It may still be a real seller.", ""]
            if suspected
            else []
        ),
        f"Name: {lead.name}",
        f"Email: {lead.email}",
        f"Region: {lead.region}",
        f"Marketplace: {lead.marketplace or 'not stated'}",
        f"Written on: {lead.source}",
        "",
        lead.notes.strip() or "No notes.",
        "",
        "Reply to this email to answer them. Everything above was typed by a visitor, so be careful with links.",
    ]
    mail.send(
        f"Lead {lead_id}",
        to=mail.owner,
        reply_to=lead.email,
        subject="Message to check from the website" if suspected else f"Interested lead: {lead.name}",
        text="\n".join(lines),
    )


router = APIRouter(prefix="/v1/leads", tags=["leads"])


@router.post("", status_code=202)
def add_lead(body: NewLead, request: Request) -> LeadReceived:
    """Saves first, then sends. Success means that the email service took the message, never only that it is saved."""
    database: Database | None = request.app.state.database
    if database is None:
        raise AppError("Messages cannot be saved right now. Please copy your message and try again later.", 503)
    limits: LeadLimits = request.app.state.lead_limits
    limits.count(client_address(request, request.app.state.settings.client_ip_header), body.email)
    if body.website:
        logger.warning("A message with the hidden field filled in was dropped")
        return LeadReceived()
    if problem := refusal(body.name, body.notes):
        raise AppError(problem, 422)
    suspected = suspicion(body.name, body.email, body.notes)
    limits.count_for_today(suspected is not None)
    try:
        with database.lead_transaction() as connection:
            row = connection.execute(
                "select outreach.save_lead(%s, %s, %s, %s, %s, %s)",
                [body.name, body.email, body.region, body.marketplace, body.notes.strip() or None, body.source],
            ).fetchone()
    except psycopg.errors.RaiseException:
        logger.error("The daily limit for leads is reached")
        raise AppError("Too many messages today. Please copy yours and try again tomorrow.", 429) from None
    lead_id = row[0] if row else None
    if lead_id is None:
        return LeadReceived()  # the same message went out already
    mail: Mail | None = request.app.state.mail
    try:
        if mail is None:
            logger.error("Lead %s was not emailed: RESEND_API_KEY and LEADS_TO are not set", lead_id)
            raise NotEmailed("email is not set up on the server")
        send_lead(mail, lead_id, body, suspected)
    except NotEmailed as failure:
        raise AppError(
            f"We saved your message, but it did not reach our inbox: {failure.reason}. Please try again later.", 503
        ) from None
    _mark_as_emailed(database, lead_id)
    return LeadReceived()


def _mark_as_emailed(database: Database, lead_id: UUID) -> None:
    try:
        with database.lead_transaction() as connection:
            connection.execute("select outreach.lead_was_emailed(%s)", [lead_id])
    except (psycopg.Error, PoolTimeout) as error:
        logger.error("Lead %s was emailed and is not marked so: %s", lead_id, type(error).__name__)
