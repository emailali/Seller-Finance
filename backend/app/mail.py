"""Sends plain-text emails through Resend: leads and issue reports to the product owner, links to members."""

import hashlib
import json
import logging
import re

import httpx2
from pydantic import SecretStr

from app.settings import Settings

logger = logging.getLogger(__name__)
# Resend's free plan takes 100 emails a day for all of these together. So each kind has a share, and none can use up
# another's: LEADS_PER_DAY, ISSUES_PER_DAY and LINKS_PER_DAY add up to less.
LEADS_PER_DAY = 60
ISSUES_PER_DAY = 15
LINKS_PER_DAY = 20


class NotEmailed(Exception):
    """`reason` goes to the person and the log, so it holds nothing that anyone typed and no address."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Mail:
    """`send` returns only when Resend accepted the email. Otherwise it raises `NotEmailed`."""

    def __init__(self, key: SecretStr, owner: str, sender: str, transport: httpx2.BaseTransport | None = None) -> None:
        self.owner = owner
        self._sender = sender
        self._client = httpx2.Client(
            base_url="https://api.resend.com",
            headers={"Authorization": f"Bearer {key.get_secret_value()}", "User-Agent": "seller-finance-api"},
            timeout=httpx2.Timeout(10, connect=5),
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def send(self, name: str, *, to: str, subject: str, text: str, reply_to: str | None = None) -> None:
        """`name`, such as "Lead <id>", is for the log and makes a repeated request harmless. No personal data in it."""
        body: dict[str, object] = {"from": self._sender, "to": [to], "subject": subject, "text": text}
        if reply_to:
            body["reply_to"] = reply_to
        # Resend keeps a key for 24 hours and refuses it for another text. So a new sender needs a new key.
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
        key = f"{name.lower().replace(' ', '-')}-{digest}"
        try:
            response = self._client.post("/emails", json=body, headers={"Idempotency-Key": key})
        except httpx2.HTTPError as error:
            logger.error("%s was not emailed: %s", name, type(error).__name__)
            raise NotEmailed("the email service did not answer") from None
        if not response.is_success:
            logger.error(
                "%s was not emailed: Resend answered %s %s", name, response.status_code, _word(response, "name")
            )
            raise NotEmailed(f"the email service refused it (code {response.status_code})")
        # A warning, because the log on the server starts at that level.
        logger.warning("%s was accepted by Resend as %s", name, _word(response, "id"))


def _word(response: httpx2.Response, name: str) -> str:
    """One short word of the answer. Never its message, which can hold an address."""
    try:
        value = response.json()[name]
    except (ValueError, KeyError, TypeError):
        return "without a reason"
    return value if isinstance(value, str) and re.fullmatch(r"[\w-]{1,60}", value) else "without a reason"


def build_mail(settings: Settings) -> Mail | None:
    if not (settings.resend_api_key and settings.leads_to):
        return None
    return Mail(settings.resend_api_key, settings.leads_to, settings.leads_from)
