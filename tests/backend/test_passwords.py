"""Links to set a password. The questions: who gets one, what does an answer give away, and what does a link open."""

import re

import pytest
from app.mail import LINKS_PER_DAY
from app.passwords import INVITATIONS_PER_ORGANIZATION, PER_ADDRESS, PER_EMAIL, TRIES_PER_ADDRESS, LinkLimits
from test_leads import Mailbox

NEW = "a much longer password"


@pytest.fixture
def mailbox(api):
    box = Mailbox(api)
    yield box
    api.state.mail = None


def ask(person, email="owner@example.com"):
    return person.post("/v1/auth/password-link", json={"email": email})


def token_in(mailbox) -> str:
    return re.search(r"http://localhost:3000/set-password#(\S+)", mailbox.sent[-1][0]["text"])[1]


def choose(person, token, password=NEW):
    return person.post("/v1/auth/password", json={"token": token, "password": password})


def sign_in(person, email="owner@example.com", password=NEW) -> int:
    return person.post("/v1/auth/login", json={"email": email, "password": password}).status_code


def test_from_a_forgotten_password_to_signing_in(mailbox, browser, owner_browser, owner):
    laptop, visitor = browser(), browser()
    laptop.sign_in("owner@example.com")
    response = ask(visitor, "Owner@Example.com ")
    assert (response.status_code, response.json()) == (202, {"requested": True})
    [(sent, headers)] = mailbox.sent
    assert (sent["to"], sent["subject"]) == (["owner@example.com"], "Set a new LedgerPulse password")
    token = token_in(mailbox)
    assert token not in str(headers)

    assert choose(visitor, token).status_code == 204
    for person in (laptop, owner_browser):
        assert person.get("/v1/auth/me").status_code == 401, "every device is signed out"
    assert sign_in(visitor, password="correct owner@example.com") == 401
    assert sign_in(visitor) == 200
    changed, _ = mailbox.sent[-1]
    assert (changed["to"], changed["subject"]) == (["owner@example.com"], "Your LedgerPulse password was changed")
    assert NEW not in str(mailbox.sent)
    assert owner.execute(
        "select count(*) from app.audit_events where event_type = 'auth.password_changed' and actor_id = "
        "(select user_id from app.sessions order by created_at desc limit 1)"
    ).fetchone() == (1,)


def test_a_link_works_once(mailbox, browser, owner_browser):
    ask(browser())
    token = token_in(mailbox)
    assert choose(browser(), token).status_code == 204
    again = choose(browser(), token, "another long password")
    assert (again.status_code, "Ask for a new one" in again.json()["detail"]) == (410, True)
    assert sign_in(browser()) == 200


def test_an_unknown_address_gets_the_same_answer_and_no_email(mailbox, browser, provider):
    known, unknown = ask(browser()), ask(browser(), provider.unknown)
    assert (known.status_code, known.content) == (unknown.status_code, unknown.content)
    assert {*known.headers} == {*unknown.headers}
    assert len(mailbox.sent) == 1


@pytest.mark.parametrize("trouble", ["sign-in service", "email service", "daily share"])
def test_trouble_after_the_answer_is_logged_without_the_address(mailbox, browser, provider, api, caplog, trouble):
    provider.down = trouble == "sign-in service"
    mailbox.status = 0 if trouble == "email service" else 200
    if trouble == "daily share":
        for _ in range(LINKS_PER_DAY):
            api.state.link_limits.count_email()
    assert ask(browser(), "private@example.com").status_code == 202
    assert not mailbox.sent
    assert re.search("did not answer|used up|not emailed", caplog.text)
    assert "private@example.com" not in caplog.text


def test_without_an_email_service_nobody_waits_for_a_link(browser, api):
    api.state.mail = None
    response = ask(browser())
    assert (response.status_code, "contact us" in response.json()["detail"]) == (503, True)


@pytest.mark.parametrize("password", ["short", "x" * 11, "x" * 73, "é" * 40, "zero\0zero\0zero"])
def test_a_wrong_password_does_not_use_the_link_up(mailbox, browser, password):
    ask(browser())
    token = token_in(mailbox)
    response = choose(browser(), token, password)
    assert response.status_code == 422
    assert password not in response.text
    assert choose(browser(), token).status_code == 204


def test_a_password_that_the_provider_refuses(mailbox, browser):
    ask(browser())
    response = choose(browser(), token_in(mailbox), "easy to guess")
    assert (response.status_code, "too easy to guess" in response.json()["detail"]) == (422, True)


def test_an_outage_keeps_the_link(mailbox, browser, provider):
    ask(browser())
    token = token_in(mailbox)
    provider.down = True
    assert choose(browser(), token).status_code == 503
    provider.down = False
    assert choose(browser(), token).status_code == 204


def test_neither_the_token_nor_the_password_is_logged(mailbox, browser, caplog):
    caplog.set_level("DEBUG")
    ask(browser())
    token = token_in(mailbox)
    choose(browser(), token)
    choose(browser(), "wrong" * 10)
    assert token not in caplog.text
    assert NEW not in caplog.text
    assert "wrongwrong" not in caplog.text


def test_only_the_app_may_ask(mailbox, browser):
    person = browser()
    person.headers["Origin"] = "https://ledgerpulse.org"
    assert ask(person).status_code == 403
    assert choose(person, "x" * 40).status_code == 403


def test_the_limits(mailbox, browser, api):
    answers = [ask(browser()).status_code for _ in range(PER_EMAIL + 1)]
    assert answers == [202] * PER_EMAIL + [429]
    api.state.link_limits = LinkLimits()
    answers = [ask(browser(), f"{number}@example.com").status_code for number in range(PER_ADDRESS + 1)]
    assert answers == [202] * PER_ADDRESS + [429]
    answers = [choose(browser(), "x" * 40).status_code for _ in range(TRIES_PER_ADDRESS + 1)]
    assert answers == [410] * TRIES_PER_ADDRESS + [429]


# Invitations


def invite(person, email="unknown@example.com", role="viewer"):
    return person.post("/v1/members", json={"email": email, "role": role})


def test_a_new_member_gets_an_account_and_a_link(mailbox, owner_browser, browser):
    response = invite(owner_browser)
    assert (response.status_code, response.json()["invitation"]) == (201, "sent")
    [(sent, _)] = mailbox.sent
    assert (sent["to"], sent["subject"]) == (["unknown@example.com"], "Your invitation to LedgerPulse")
    newcomer = browser()
    assert choose(newcomer, token_in(mailbox)).status_code == 204
    assert sign_in(newcomer, "unknown@example.com") == 200
    me = newcomer.get("/v1/auth/me").json()
    assert [one["role"] for one in me["organizations"]] == ["viewer"]


def test_someone_with_an_account_gets_no_link(mailbox, owner_browser):
    response = invite(owner_browser, "colleague@example.com")
    assert (response.status_code, response.json()["invitation"], mailbox.sent) == (201, None, [])


def test_an_invitation_that_does_not_go_out_is_not_called_sent(mailbox, owner_browser):
    mailbox.status = 403
    response = invite(owner_browser)
    assert (response.status_code, response.json()["invitation"]) == (201, "not_sent")


def test_without_an_email_service_no_account_is_made(owner_browser, provider, api):
    api.state.mail = None
    assert invite(owner_browser).status_code == 404
    assert "unknown@example.com" not in provider.users


def test_only_an_owner_invites(mailbox, join, provider):
    for role in ("accountant", "viewer"):
        assert invite(join(role)).status_code == 403
    assert (mailbox.sent, "unknown@example.com" in provider.users) == ([], False)


def test_the_limit_of_invitations(mailbox, owner_browser, provider):
    answers = []
    for number in range(INVITATIONS_PER_ORGANIZATION + 1):
        provider.unknown = f"new{number}@example.com"
        answers.append(invite(owner_browser, provider.unknown).status_code)
    assert answers == [201] * INVITATIONS_PER_ORGANIZATION + [429]
    assert provider.unknown not in provider.users


def test_invitations_count_against_the_emails_of_the_day(mailbox, owner_browser, provider, api):
    for _ in range(LINKS_PER_DAY):
        api.state.link_limits.count_email()
    assert invite(owner_browser).status_code == 429
    assert (mailbox.sent, "unknown@example.com" in provider.users) == ([], False)


def test_the_person_and_not_the_product_owner_hears_about_the_change(mailbox, browser):
    ask(browser(), "somebody@example.com")
    assert choose(browser(), token_in(mailbox)).status_code == 204
    changed, _ = mailbox.sent[-1]
    assert (changed["to"], changed["subject"]) == (["somebody@example.com"], "Your LedgerPulse password was changed")
