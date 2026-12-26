"""Problems that signed-in people report from the bottom of a page.

A report holds what the person wrote and four facts about the browser. Files, rows, names and emails are never attached,
and what looks like one in the text is taken out. It goes to the product owner by email. The app keeps no copy, only an
audit event with a reference.
"""

import logging
from datetime import UTC
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Request
from psycopg_pool import PoolTimeout
from pydantic import AfterValidator, AwareDatetime, BaseModel, Field

from app.audit import record
from app.auth import get_identity_provider
from app.errors import AppError
from app.identity import IdentityProvider
from app.limits import DAY_SECONDS, RecentCounts
from app.mail import ISSUES_PER_DAY, Mail, NotEmailed
from app.redaction import redact
from app.requests import RequestBody, not_blank, storable
from app.sessions import CurrentSession

logger = logging.getLogger(__name__)

PER_PERSON = 5
PER_ORGANIZATION = 10
REQUESTS_PER_PERSON = 2
WINDOW_SECONDS = 60 * 60

IssueKind = Literal["wrong_figure", "upload", "not_working", "unclear", "other"]
_SUBJECT: dict[IssueKind, str] = {
    "wrong_figure": "a figure looks wrong",
    "upload": "a problem with an upload",
    "not_working": "something does not work",
    "unclear": "something is unclear",
    "other": "something else",
}


class NewIssue(RequestBody):
    # Made by the form, so that a second try of the same report is not a second email.
    reference: UUID
    kind: IssueKind
    message: Annotated[str, Field(max_length=2000), AfterValidator(storable), AfterValidator(not_blank)]
    # The path alone, never with a query, which can hold an order number.
    page: str = Field(pattern=r"^/[a-z-]{0,40}$")
    build: str = Field(pattern=r"^(?:[0-9a-f]{7,40}|unknown)$")
    viewport: str = Field(pattern=r"^[1-9][0-9]{1,4}x[1-9][0-9]{1,4}$")
    occurred_at: AwareDatetime
    # Off unless the person ticks it. Then their email is read from the sign-in service and used for the reply only.
    wants_answer: bool = False


class IssueReceived(BaseModel):
    """The email service took the report."""

    reference: UUID


class IssueLimits:
    def __init__(self) -> None:
        self._counts = RecentCounts()

    def count(self, user_id: UUID, organization_id: UUID) -> None:
        self._counts.take(
            {("person", str(user_id)): PER_PERSON, ("organization", str(organization_id)): PER_ORGANIZATION},
            WINDOW_SECONDS,
            "Too many reports in one hour. Please copy yours and try again later.",
        )
        self._count_email("Too many reports today. Please copy yours and try again tomorrow.")

    def count_organization_request(self, user_id: UUID) -> None:
        """These share the day with the reports, because both go to the product owner."""
        self._counts.take(
            {("organization-request", str(user_id)): REQUESTS_PER_PERSON},
            DAY_SECONDS,
            "You asked for a workspace already. We will answer by email.",
        )
        self._count_email("Too many requests today. Please try again tomorrow.")

    def _count_email(self, problem: str) -> None:
        self._counts.take({("day", "all"): ISSUES_PER_DAY}, DAY_SECONDS, problem)


router = APIRouter(prefix="/v1/issues", tags=["issues"])


@router.post("", status_code=202)
def report_issue(
    body: NewIssue,
    request: Request,
    session: CurrentSession,
    provider: Annotated[IdentityProvider, Depends(get_identity_provider)],
) -> IssueReceived:
    """For every member, also a viewer: it changes nothing in the organization."""
    if session.organization_id is None or session.role is None:
        raise AppError("Choose an organization first.", 409)
    limits: IssueLimits = request.app.state.issue_limits
    limits.count(session.user_id, session.organization_id)
    answer_to = None
    if body.wants_answer:
        account = provider.accounts([session.user_id]).get(session.user_id)
        answer_to = account.email if account else None
        if answer_to is None:
            raise AppError("Your email address cannot be read right now. Try again, or send it without an answer.", 503)
    mail: Mail | None = request.app.state.mail
    try:
        if mail is None:
            logger.error("Issue %s was not emailed: RESEND_API_KEY and LEADS_TO are not set", body.reference)
            raise NotEmailed("email is not set up on the server")
        mail.send(
            f"Issue {body.reference}",
            to=mail.owner,
            reply_to=answer_to,
            subject=f"Issue in the app: {_SUBJECT[body.kind]}",
            text=_text(body, has_answer_address=answer_to is not None),
        )
    except NotEmailed as failure:
        raise AppError(f"Your report was not sent: {failure.reason}. Please try again later.", 503) from None
    try:
        with session.database.tenant_transaction(session.user_id, session.organization_id) as connection:
            details = {"kind": body.kind, "page": body.page}
            entity = ("issue", body.reference)
            record(
                connection, session.organization_id, session.user_id, "issue.reported", entity=entity, details=details
            )
    except (psycopg.Error, PoolTimeout) as error:  # the report is out already
        logger.error("Issue %s has no audit event: %s", body.reference, type(error).__name__)
    return IssueReceived(reference=body.reference)


def _text(issue: NewIssue, has_answer_address: bool) -> str:
    return "\n".join(
        [
            redact(issue.message),
            "",
            f"Kind: {_SUBJECT[issue.kind]}",
            f"Page: {issue.page}",
            f"Version: {issue.build}",
            f"Window: {issue.viewport}",
            f"Time: {issue.occurred_at.astimezone(UTC):%Y-%m-%d %H:%M:%S} UTC",
            f"Reference: {issue.reference}",
            "",
            "The person would like an answer. Reply to this email."
            if has_answer_address
            else "The person did not ask for an answer. The audit event with this reference shows the workspace.",
            "What looked like an email address, a long number, a link or a table row was taken out before sending.",
        ]
    )
