"""People who ask for an invitation, and members who write from inside the app.

Anyone on the internet can call this. So it needs the app's own origin (request_guard.py), counts by address, saves with
a function that can only add, and gives nothing back. Names, emails and notes are never written to a log.
"""

import hashlib
import json
import logging
import math
import re
import threading
import time
from collections.abc import Callable
from typing import Annotated, Literal
from uuid import UUID

import httpx2
import psycopg
from fastapi import APIRouter, Request
from psycopg_pool import PoolTimeout
from pydantic import AfterValidator, BaseModel, Field, SecretStr

from app.auth import Email
from app.database import Database
from app.errors import AppError
from app.lead_filter import refusal, suspicion
from app.requests import RequestBody, not_blank, storable
from app.settings import Settings
from app.sign_in_limits import client_address, network_of

logger = logging.getLogger(__name__)

PER_ADDRESS = 5
PER_EMAIL = 5
WINDOW_SECONDS = 60 * 60
DAY_SECONDS = 24 * 60 * 60
# Resend's free plan takes 100 emails a day. Past that it would refuse the leads that matter too.
PER_DAY = 80
SUSPECTED_PER_DAY = 10
_KEYS_KEPT = 10_000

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
    """Counts in memory, like the sign-in limits, and with the same rule: one process."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._sent: dict[tuple[str, str], list[float]] = {}

    def count(self, address: str, email: str) -> None:
        """Every try counts, also one that is refused later on."""
        self._take(
            {("address", network_of(address)): PER_ADDRESS, ("email", email): PER_EMAIL},
            WINDOW_SECONDS,
            "Too many messages from this connection or email address. Please try again in an hour.",
        )

    def count_for_today(self, suspected: bool) -> None:
        """Suspected junk has a small share of its own, so a wave of it leaves room for real messages."""
        limits = {("day", "all"): PER_DAY}
        if suspected:
            limits["day", "suspected"] = SUSPECTED_PER_DAY
        self._take(limits, DAY_SECONDS, "Too many messages today. Please copy yours and try again tomorrow.")

    def _take(self, limits: dict[tuple[str, str], int], window: int, problem: str) -> None:
        """One from each, or none and a 429."""
        with self._lock:
            now = self._clock()
            if len(self._sent) >= _KEYS_KEPT:
                self._sent = {key: times for key, times in self._sent.items() if times[-1] > now - DAY_SECONDS}
            recent = {key: [moment for moment in self._sent.get(key, []) if moment > now - window] for key in limits}
            waits = [recent[key][0] + window - now for key, limit in limits.items() if len(recent[key]) >= limit]
            if waits:
                raise AppError(problem, 429, {"Retry-After": str(max(1, math.ceil(max(waits))))})
            for key, times in recent.items():
                self._sent[key] = [*times, now]


class NotEmailed(Exception):
    """`reason` goes to the visitor and the log, so it holds nothing that anyone typed and no address."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class LeadMail:
    """Sends each lead to the product owner through Resend. Raises `NotEmailed` unless Resend accepted it."""

    def __init__(self, key: SecretStr, to: str, sender: str, transport: httpx2.BaseTransport | None = None) -> None:
        self._to = to
        self._sender = sender
        self._client = httpx2.Client(
            base_url="https://api.resend.com",
            headers={"Authorization": f"Bearer {key.get_secret_value()}", "User-Agent": "seller-finance-api"},
            timeout=httpx2.Timeout(10, connect=5),
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def send(self, lead_id: UUID, lead: NewLead, suspected: str | None = None) -> None:
        """`suspected` says why it may be junk. The email does not use that word, because Gmail then files it as spam."""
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
        body = {
            "from": self._sender,
            "to": [self._to],
            "reply_to": lead.email,
            "subject": "Message to check from the website" if suspected else f"Interested lead: {lead.name}",
            "text": "\n".join(lines),
        }
        # Resend keeps a key for 24 hours and refuses it for another text. So a new sender needs a new key.
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
        try:
            response = self._client.post("/emails", json=body, headers={"Idempotency-Key": f"lead-{lead_id}-{digest}"})
        except httpx2.HTTPError as error:
            logger.error("Lead %s was not emailed: %s", lead_id, type(error).__name__)
            raise NotEmailed("the email service did not answer") from None
        if not response.is_success:
            logger.error(
                "Lead %s was not emailed: Resend answered %s %s", lead_id, response.status_code, _word(response, "name")
            )
            raise NotEmailed(f"the email service refused it (code {response.status_code})")
        # A warning, because the log on the server starts at that level.
        logger.warning("Lead %s was accepted by Resend as %s", lead_id, _word(response, "id"))


def _word(response: httpx2.Response, name: str) -> str:
    """One short word of the answer. Never its message, which can hold an address."""
    try:
        value = response.json()[name]
    except (ValueError, KeyError, TypeError):
        return "without a reason"
    return value if isinstance(value, str) and re.fullmatch(r"[\w-]{1,60}", value) else "without a reason"


def build_lead_mail(settings: Settings) -> LeadMail | None:
    if not (settings.resend_api_key and settings.leads_to):
        return None
    return LeadMail(settings.resend_api_key, settings.leads_to, settings.leads_from)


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
    mail: LeadMail | None = request.app.state.lead_mail
    try:
        if mail is None:
            logger.error("Lead %s was not emailed: RESEND_API_KEY and LEADS_TO are not set", lead_id)
            raise NotEmailed("email is not set up on the server")
        mail.send(lead_id, body, suspected)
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
