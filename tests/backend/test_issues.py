"""Reports from the bottom of a page: who may send one, what is in it, and above all what is not."""

import json
import logging
import uuid
from pathlib import Path

import pytest
from app.errors import AppError
from app.identity import Account
from app.issues import PER_ORGANIZATION, PER_PERSON, IssueLimits
from app.mail import ISSUES_PER_DAY, LEADS_PER_DAY, LINKS_PER_DAY
from app.redaction import redact
from test_leads import Mailbox

CASES = json.loads((Path(__file__).parents[1] / "fixtures" / "redaction.json").read_text(encoding="utf-8"))


def issue(**more) -> dict:
    return {
        "reference": str(uuid.uuid4()),
        "kind": "wrong_figure",
        "message": "The payout of December looks wrong.",
        "page": "/analytics",
        "build": "e655259",
        "viewport": "1280x800",
        "occurred_at": "2026-12-26T05:04:03+04:00",
    } | more


@pytest.fixture
def mailbox(api):
    api.state.issue_limits = IssueLimits()
    box = Mailbox(api)
    yield box
    api.state.mail = None


@pytest.mark.parametrize(("text", "expected"), [case[1:] for case in CASES], ids=[case[0] for case in CASES])
def test_redaction(text, expected):
    assert redact(text) == expected
    assert redact(expected) == expected


def test_a_long_text_is_redacted_quickly():
    for text in ("1 " * 1000, "a@" * 1000, "AE07 " * 400, "1." * 1000, "," * 2000, "a." * 1000, "(" * 2000):
        redact(text)  # a slow pattern would hang here


def test_a_report_reaches_the_owner_and_holds_only_what_it_should(mailbox, owner_browser, owner):
    body = issue(message="Mona (mona@example.com) paid 50.00\n994810221\t404-1234567-7654321\tMona\t50.00")
    response = owner_browser.post("/v1/issues", json=body)
    assert (response.status_code, response.json()) == (202, {"reference": body["reference"]})
    [(sent, headers)] = mailbox.sent
    assert (sent["to"], sent["subject"]) == (["owner@example.com"], "Issue in the app: a figure looks wrong")
    assert "reply_to" not in sent
    assert headers["idempotency-key"].startswith(f"issue-{body['reference']}-")
    assert sent["text"].split("\n")[:9] == [
        "Mona ([email removed]) paid 50.00",
        "[table row removed]",
        "",
        "Kind: a figure looks wrong",
        "Page: /analytics",
        "Version: e655259",
        "Window: 1280x800",
        "Time: 2026-12-26 01:04:03 UTC",
        f"Reference: {body['reference']}",
    ]
    saved = owner.execute(
        "select event_type, entity_type, details from app.audit_events where entity_id = %s", [body["reference"]]
    ).fetchall()
    assert saved == [("issue.reported", "issue", {"kind": "wrong_figure", "page": "/analytics"})]


def test_the_same_report_again_has_the_same_key(mailbox, owner_browser):
    body = issue()
    for _ in range(2):
        assert owner_browser.post("/v1/issues", json=body).status_code == 202
    first, second = (headers["idempotency-key"] for _, headers in mailbox.sent)
    assert first == second


def test_the_email_address_is_added_only_when_asked_for(mailbox, owner_browser, api, monkeypatch):
    monkeypatch.setattr(
        api.state.identity_provider, "accounts", lambda ids: {one: Account("member@example.com") for one in ids}
    )
    assert owner_browser.post("/v1/issues", json=issue()).status_code == 202
    assert owner_browser.post("/v1/issues", json=issue(wants_answer=True)).status_code == 202
    without, with_address = (sent for sent, _ in mailbox.sent)
    assert "member@example.com" not in json.dumps(without)
    assert with_address["reply_to"] == "member@example.com"
    monkeypatch.setattr(api.state.identity_provider, "accounts", lambda ids: {})
    response = owner_browser.post("/v1/issues", json=issue(wants_answer=True))
    assert (response.status_code, len(mailbox.sent)) == (503, 2)
    assert "send it without an answer" in response.json()["detail"]


def test_a_viewer_may_report_and_a_stranger_may_not(mailbox, browser, join):
    viewer = join("viewer")
    mailbox.sent.clear()  # the viewer was told that they were added
    assert viewer.post("/v1/issues", json=issue()).status_code == 202
    assert browser().post("/v1/issues", json=issue()).status_code == 401
    assert len(mailbox.sent) == 1


def test_without_a_chosen_workspace(mailbox, browser, join, owner_browser, new_organization):
    viewer = join("viewer")
    mailbox.sent.clear()
    assert owner_browser.delete(f"/v1/members/{viewer.user_id}").status_code == 204
    response = viewer.post("/v1/issues", json=issue())
    assert response.status_code in (401, 409)
    for name in ("First", "Second"):
        new_organization(name, "both@example.com")
    undecided = browser()
    undecided.sign_in("both@example.com")
    assert undecided.post("/v1/issues", json=issue()).status_code == 409
    assert not mailbox.sent


def test_the_csrf_token_is_needed(mailbox, owner_browser):
    assert owner_browser.post("/v1/issues", json=issue(), headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert not mailbox.sent


@pytest.mark.parametrize(
    "wrong",
    [
        {"message": "  "},
        {"message": "x" * 2001},
        {"message": "a\0b"},
        {"page": "/analytics?order=404-1234567-7654321"},
        {"page": "/orders/404"},
        {"page": "https://example.com/"},
        {"build": "Mona Example"},
        {"viewport": "wide"},
        {"viewport": "1280x800; Mona"},
        {"occurred_at": "2026-12-26T05:04:03"},
        {"occurred_at": "yesterday"},
        {"kind": "praise"},
        {"reference": "1"},
        {"rows": "994810221"},
        {"file": "settlement.csv"},
        {"email": "mona@example.com"},
    ],
)
def test_anything_else_is_refused(mailbox, owner_browser, wrong):
    assert owner_browser.post("/v1/issues", json=issue(**wrong)).status_code == 422
    assert not mailbox.sent


@pytest.mark.parametrize(
    ("status", "reason"), [(0, "did not answer"), (403, r"refused it (code 403)"), (None, "not set up on the server")]
)
def test_a_report_that_did_not_go_out_says_so(mailbox, owner_browser, api, owner, caplog, status, reason):
    if status is None:
        api.state.mail = None
    mailbox.status = status
    body = issue(message="secret words")
    response = owner_browser.post("/v1/issues", json=body)
    assert response.status_code == 503
    assert reason in response.json()["detail"]
    assert "secret words" not in caplog.text
    assert not owner.execute("select 1 from app.audit_events where entity_id = %s", [body["reference"]]).fetchall()


def test_the_log_has_the_reference_and_not_the_text(mailbox, owner_browser, caplog):
    caplog.set_level(logging.DEBUG)
    body = issue(message="secret words")
    assert owner_browser.post("/v1/issues", json=body).status_code == 202
    assert body["reference"] in caplog.text
    assert "secret words" not in caplog.text


def test_too_many_reports(mailbox, owner_browser):
    answers = [owner_browser.post("/v1/issues", json=issue()).status_code for _ in range(PER_PERSON + 1)]
    assert answers == [202] * PER_PERSON + [429]
    assert len(mailbox.sent) == PER_PERSON


def test_the_limits_of_an_organization_and_of_a_day():
    limits, organization = IssueLimits(), uuid.uuid4()
    for _ in range(PER_ORGANIZATION):
        limits.count(uuid.uuid4(), organization)
    with pytest.raises(AppError, match="one hour"):
        limits.count(uuid.uuid4(), organization)
    for _ in range(ISSUES_PER_DAY - PER_ORGANIZATION):
        limits.count(uuid.uuid4(), uuid.uuid4())
    with pytest.raises(AppError, match="today"):
        limits.count(uuid.uuid4(), uuid.uuid4())


def test_the_shares_fit_into_the_free_plan_of_the_email_service():
    assert LEADS_PER_DAY + ISSUES_PER_DAY + LINKS_PER_DAY <= 100
