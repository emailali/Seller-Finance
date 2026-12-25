"""People who ask for an invitation, and members who write from inside the app.

Anyone on the internet can call this. So it needs the app's own origin (request_guard.py), counts by address, saves with
a function that can only add, and gives nothing back. Names, emails and notes are never written to a log.
"""

import logging
import math
import threading
import time
from collections.abc import Callable
from typing import Annotated, Literal
from uuid import UUID

import httpx2
import psycopg
from fastapi import APIRouter, BackgroundTasks, Request
from psycopg_pool import PoolTimeout
from pydantic import AfterValidator, BaseModel, Field, SecretStr

from app.auth import Email
from app.database import Database
from app.errors import AppError
from app.requests import RequestBody, not_blank, storable
from app.settings import Settings
from app.sign_in_limits import client_address, network_of

logger = logging.getLogger(__name__)

PER_ADDRESS = 5
WINDOW_SECONDS = 60 * 60
_ADDRESSES_KEPT = 10_000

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
    """The same for a new message, a repeated one and one that is dropped."""

    received: Literal[True] = True


class LeadLimits:
    """Counts in memory, like the sign-in limits, and with the same rule: one process."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._sent: dict[str, list[float]] = {}

    def count(self, address: str) -> None:
        network = network_of(address)
        with self._lock:
            now = self._clock()
            if len(self._sent) >= _ADDRESSES_KEPT:
                self._sent = {key: times for key, times in self._sent.items() if times[-1] > now - WINDOW_SECONDS}
            recent = [moment for moment in self._sent.get(network, []) if moment > now - WINDOW_SECONDS]
            if len(recent) >= PER_ADDRESS:
                wait = math.ceil(recent[0] + WINDOW_SECONDS - now)
                raise AppError(
                    "Too many messages from this connection. Please try again in an hour.",
                    429,
                    {"Retry-After": str(max(1, wait))},
                )
            self._sent[network] = [*recent, now]


class LeadMail:
    """Sends each lead to the product owner through Resend. Without it, leads are only in the database."""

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

    def send(self, lead_id: UUID, lead: NewLead) -> bool:
        lines = [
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
            "subject": f"Interested lead: {lead.name}",
            "text": "\n".join(lines),
        }
        try:
            response = self._client.post("/emails", json=body, headers={"Idempotency-Key": f"lead-{lead_id}"})
        except httpx2.HTTPError as error:
            logger.error("A lead was saved and not emailed: %s", type(error).__name__)
            return False
        if not response.is_success:
            logger.error("A lead was saved and not emailed: the mail service answered %s", response.status_code)
        return response.is_success


def build_lead_mail(settings: Settings) -> LeadMail | None:
    if not (settings.resend_api_key and settings.leads_to):
        return None
    return LeadMail(settings.resend_api_key, settings.leads_to, settings.leads_from)


router = APIRouter(prefix="/v1/leads", tags=["leads"])


@router.post("", status_code=202)
def add_lead(body: NewLead, request: Request, after: BackgroundTasks) -> LeadReceived:
    database: Database | None = request.app.state.database
    if database is None:
        raise AppError("Messages cannot be saved right now. Please copy your message and try again later.", 503)
    limits: LeadLimits = request.app.state.lead_limits
    limits.count(client_address(request, request.app.state.settings.client_ip_header))
    if body.website:
        logger.warning("A message with the hidden field filled in was dropped")
        return LeadReceived()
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
    mail: LeadMail | None = request.app.state.lead_mail
    if lead_id is not None and mail is not None:
        after.add_task(_send, database, mail, lead_id, body)
    return LeadReceived()


def _send(database: Database, mail: LeadMail, lead_id: UUID, lead: NewLead) -> None:
    if not mail.send(lead_id, lead):
        return
    try:
        with database.lead_transaction() as connection:
            connection.execute("select outreach.lead_was_emailed(%s)", [lead_id])
    except (psycopg.Error, PoolTimeout) as error:
        logger.error("A lead was emailed and is not marked so: %s", type(error).__name__)
