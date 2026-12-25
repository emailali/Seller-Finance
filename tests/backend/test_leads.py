"""The form of the public page. Anyone can send it, so most of this is about people who misuse it."""

import json
import logging
import uuid

import httpx2
import pytest
from app.errors import AppError
from app.leads import PER_ADDRESS, WINDOW_SECONDS, LeadLimits, LeadMail
from app.settings import SettingsError, load_settings
from psycopg import errors
from pydantic import SecretStr

LEAD = {"name": "Mona Example", "region": "Dubai", "marketplace": "Noon", "notes": "Two shops", "source": "welcome"}


def lead(**more) -> dict:
    return LEAD | {"email": f"{uuid.uuid4().hex}@example.com"} | more


def saved(owner, email: str) -> list[tuple]:
    return owner.execute(
        "select name, region, marketplace, notes, source, emailed_at is not null from outreach.leads where email = %s",
        [email],
    ).fetchall()


class Mailbox:
    """Stands in for Resend."""

    def __init__(self, api, status: int = 200) -> None:
        self.sent: list[tuple[dict, httpx2.Headers]] = []
        self.status = status
        transport = httpx2.MockTransport(self.answer)
        api.state.lead_mail = LeadMail(SecretStr("re_secret"), "owner@example.com", "App <a@example.com>", transport)

    def answer(self, request: httpx2.Request) -> httpx2.Response:
        if self.status == 0:
            raise httpx2.ConnectError("no answer")
        self.sent.append((json.loads(request.content), request.headers))
        if self.status != 200:
            return httpx2.Response(
                self.status, json={"name": "validation_error", "message": "Only to owner@example.com"}
            )
        return httpx2.Response(200, json={"id": "49a3999c-0ce1-4ea6-ab68-afcd6dc2e794"})


@pytest.fixture
def mailbox(api):
    box = Mailbox(api)
    yield box
    api.state.lead_mail = None


def test_a_visitor_without_an_account_is_saved(mailbox, browser, owner):
    body = lead(name="  Mona \n Example ", email="Mona." + lead()["email"].upper())
    response = browser().post("/v1/leads", json=body)
    assert (response.status_code, response.json()) == (202, {"received": True})
    assert response.headers["cache-control"] == "no-store"
    assert saved(owner, body["email"].lower()) == [("Mona Example", "Dubai", "Noon", "Two shops", "welcome", True)]


def test_only_name_email_and_region_are_needed(mailbox, browser, owner):
    body = lead()
    del body["marketplace"], body["notes"]
    assert browser().post("/v1/leads", json=body).status_code == 202
    assert saved(owner, body["email"]) == [("Mona Example", "Dubai", None, None, "welcome", True)]


@pytest.mark.parametrize(
    "wrong",
    [
        {"name": " "}, {"name": "x" * 101}, {"name": "a\0b"}, {"email": "nobody"},
        {"email": "a@example.com, b@example.com"}, {"email": "a@example.com\nBcc: b@example.com"},
        {"region": "Atlantis"}, {"region": None}, {"marketplace": "Shop"},
        {"notes": "x" * 2001}, {"source": "https://example.com"}, {"organization_id": str(uuid.uuid4())},
    ],
)  # fmt: skip
def test_what_is_not_a_lead_is_refused(browser, owner, wrong):
    before = owner.execute("select count(*) from outreach.leads").fetchone()
    assert browser().post("/v1/leads", json=lead(**wrong)).status_code == 422
    assert owner.execute("select count(*) from outreach.leads").fetchone() == before


def test_another_website_cannot_send_it(browser, owner):
    body = lead()
    assert browser().post("/v1/leads", json=body, headers={"Origin": "https://evil.example"}).status_code == 403
    assert saved(owner, body["email"]) == []


def test_it_is_emailed_once_and_can_be_answered(mailbox, browser, owner):
    body = lead()
    for _ in range(3):
        assert browser().post("/v1/leads", json=body).status_code == 202
    ((message, headers),) = mailbox.sent
    assert (message["to"], message["reply_to"]) == (["owner@example.com"], body["email"])
    assert message["subject"] == "Interested lead: Mona Example"
    assert all(part in message["text"] for part in ("Dubai", "Noon", "Two shops", "welcome", body["email"]))
    assert headers["idempotency-key"].startswith("lead-")
    assert [row[-1] for row in saved(owner, body["email"])] == [True]
    assert browser().post("/v1/leads", json=body | {"notes": "One more thing"}).status_code == 202
    assert len(mailbox.sent) == 2


@pytest.mark.parametrize(
    ("status", "reason"),
    [(0, "did not answer"), (401, "refused it (code 401)"), (403, "refused it (code 403)"), (500, "code 500")],
)
def test_a_failed_email_is_an_error_and_can_be_tried_again(mailbox, browser, owner, caplog, status, reason):
    """A lead that nobody hears of is worse than an error, so "sent" never means "only saved"."""
    mailbox.status, body, person = status, lead(), browser()
    answer = person.post("/v1/leads", json=body)
    assert answer.status_code == 503
    assert "We saved your message, but it did not reach our inbox" in answer.json()["detail"]
    assert reason in answer.json()["detail"]
    assert "owner@example.com" not in answer.text
    assert [row[-1] for row in saved(owner, body["email"])] == [False]
    assert "was not emailed" in caplog.text
    assert ("validation_error" in caplog.text) == (status != 0)
    mailbox.status, mailbox.sent = 200, []
    assert person.post("/v1/leads", json=body).status_code == 202
    assert (len(mailbox.sent), [row[-1] for row in saved(owner, body["email"])]) == (1, [True])


def test_without_a_mail_service_the_form_says_so(browser, owner, caplog):
    body, person = lead(), browser()
    for _ in range(2):
        answer = person.post("/v1/leads", json=body)
        assert (answer.status_code, "email is not set up" in answer.json()["detail"]) == (503, True)
    assert len(saved(owner, body["email"])) == 1
    assert "RESEND_API_KEY and LEADS_TO are not set" in caplog.text


def test_a_corrected_message_is_one_of_its_own(mailbox, browser):
    body = lead()
    for change in ({}, {"name": "Mona Corrected"}, {"region": "Ajman"}, {"marketplace": None}):
        assert browser().post("/v1/leads", json=body | change).status_code == 202
    assert len({headers["idempotency-key"] for _, headers in mailbox.sent}) == 4


def test_nothing_personal_is_logged(mailbox, browser, caplog):
    body = lead(notes="My phone is 0501234567")
    with caplog.at_level(logging.DEBUG):
        for mailbox.status in (500, 200):
            browser().post("/v1/leads", json=body)
    assert "accepted by Resend as 49a3999c" in caplog.text
    for private in (body["email"], "Mona", "0501234567", "re_secret", "owner@example.com"):
        assert private not in caplog.text


def test_the_hidden_field_gives_a_program_away(mailbox, browser, owner):
    body = lead(website="https://spam.example")
    answer = browser().post("/v1/leads", json=body)
    assert (answer.status_code, answer.json()) == (202, {"received": True})
    assert (saved(owner, body["email"]), mailbox.sent) == ([], [])


def test_one_address_can_send_only_a_few(mailbox, browser, owner):
    person = browser()
    answers = [person.post("/v1/leads", json=lead()) for _ in range(PER_ADDRESS + 1)]
    assert [answer.status_code for answer in answers] == [202] * PER_ADDRESS + [429]
    assert int(answers[-1].headers["retry-after"]) <= WINDOW_SECONDS


def test_the_limit_ends_after_an_hour_and_counts_each_address():
    now = [0.0]
    limits = LeadLimits(lambda: now[0])
    for _ in range(PER_ADDRESS):
        limits.count("2001:db8::1")
    with pytest.raises(AppError):
        limits.count("2001:db8::2")  # one home has all of these addresses
    limits.count("192.0.2.1")
    now[0] = WINDOW_SECONDS + 1.0
    limits.count("2001:db8::1")


def test_a_flood_from_many_addresses_stops_for_the_day(api, browser, owner):
    with owner.transaction(force_rollback=False):
        owner.execute(
            """insert into outreach.leads (name, email, region, source)
               select 'Flood', 'flood' || n || '@example.com', 'Dubai', 'test' from generate_series(1, 500) as n"""
        )
    try:
        body = lead()
        response = browser().post("/v1/leads", json=body)
        assert (response.status_code, saved(owner, body["email"])) == (429, [])
    finally:
        owner.execute("delete from outreach.leads where source = 'test'")


def test_the_backend_can_read_no_lead(database):
    for statement in (
        "select * from outreach.leads",
        "insert into outreach.leads default values",
        "delete from outreach.leads",
    ):
        with pytest.raises(errors.InsufficientPrivilege), database.lead_transaction() as connection:
            connection.execute(statement)


def test_the_mail_settings_go_together(environment, development):
    base = {"APP_ENV": "development", "ALLOWED_ORIGINS": "http://localhost:3000"}
    environment(**base, RESEND_API_KEY="re_secret")
    with pytest.raises(SettingsError, match="RESEND_API_KEY and LEADS_TO") as problem:
        load_settings(env_file=None)
    assert "re_secret" not in str(problem.value)
    environment(**base, RESEND_API_KEY="re_secret", LEADS_TO="not an address")
    with pytest.raises(SettingsError, match="LEADS_TO"):
        load_settings(env_file=None)
    environment(**base, RESEND_API_KEY="re_secret", LEADS_TO="owner@example.com")
    assert load_settings(env_file=None).leads_to == "owner@example.com"
