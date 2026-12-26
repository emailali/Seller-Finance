"""The Supabase provider against scripted answers. Their shapes come from the source of Supabase Auth."""

import base64
import json
import logging
import threading
import uuid

import httpx2
import pytest
from app.identity import (
    Account,
    Identity,
    IdentityUnavailable,
    PasswordRefused,
    SupabaseIdentityProvider,
    build_identity_provider,
)
from app.settings import load_settings
from pydantic import SecretStr

EMAIL = "person@example.com"
PASSWORD = SecretStr("very-private-password")
KEY = "sb_secret_only-for-tests"
USER = uuid.uuid4()


@pytest.fixture
def supabase():
    """Builds a provider whose requests go to a function, and keeps the requests."""
    providers = []

    def build(answer) -> SupabaseIdentityProvider:
        def handle(request: httpx2.Request) -> httpx2.Response:
            provider.requests.append(request)
            return answer(request) if callable(answer) else answer

        provider = SupabaseIdentityProvider(
            "https://abc.supabase.co", SecretStr(KEY), transport=httpx2.MockTransport(handle)
        )
        provider.requests = []
        providers.append(provider)
        return provider

    yield build
    for provider in providers:
        provider.close()


def refusal(status: int, code: str, *, in_header: bool = True) -> httpx2.Response:
    headers = {"x-sb-error-code": code} if in_header else {}
    return httpx2.Response(status, headers=headers, json={"code": status, "error_code": code, "msg": f"About {EMAIL}"})


def signed_in(user_id: object = USER) -> httpx2.Response:
    return httpx2.Response(200, json={"access_token": "token", "user": {"id": str(user_id), "email": EMAIL}})


# Passwords


def test_correct_password(supabase):
    provider = supabase(signed_in())
    assert provider.verify_password(EMAIL, PASSWORD, "203.0.113.7") == Identity(USER)
    request = provider.requests[0]
    assert (request.method, str(request.url)) == (
        "POST",
        "https://abc.supabase.co/auth/v1/token?grant_type=password",
    )
    assert json.loads(request.content) == {"email": EMAIL, "password": PASSWORD.get_secret_value()}
    assert request.headers["apikey"] == KEY
    assert "authorization" not in request.headers
    assert request.headers["sb-forwarded-for"] == "203.0.113.7"


def test_no_address_is_sent_when_it_is_unknown(supabase):
    provider = supabase(signed_in())
    provider.verify_password(EMAIL, PASSWORD)
    assert "sb-forwarded-for" not in provider.requests[0].headers


@pytest.mark.parametrize("code", ["invalid_credentials", "email_not_confirmed", "user_banned"])
@pytest.mark.parametrize("in_header", [True, False])
def test_refused_sign_ins_look_the_same(supabase, code, in_header):
    assert supabase(refusal(400, code, in_header=in_header)).verify_password(EMAIL, PASSWORD) is None


def _timeout(_):
    raise httpx2.ReadTimeout(f"timed out for {EMAIL}")


def _no_connection(_):
    raise httpx2.ConnectError(f"no route for {EMAIL}")


@pytest.mark.parametrize(
    "answer",
    [
        _timeout,
        _no_connection,
        refusal(400, "validation_failed"),
        refusal(400, "captcha_failed"),
        refusal(401, "no_authorization"),
        refusal(403, "invalid_credentials"),
        refusal(422, "email_provider_disabled"),
        refusal(429, "over_request_rate_limit"),
        refusal(500, "unexpected_failure"),
        httpx2.Response(502, text=f"<html>{EMAIL}</html>"),
        httpx2.Response(400, json=["not", "an", "object"]),
        httpx2.Response(302, headers={"location": "https://elsewhere.example"}),
        httpx2.Response(200, text="<html>"),
        httpx2.Response(200, json=[]),
        httpx2.Response(200, json={}),
        httpx2.Response(200, json={"user": None}),
        httpx2.Response(200, json={"user": {"id": None}}),
        signed_in("not-an-id"),
        httpx2.Response(202, json={"user": {"id": str(USER)}, "users": [{"id": str(USER), "email": EMAIL}]}),
        httpx2.Response(403, json={"user": {"id": str(USER)}, "users": [{"id": str(USER), "email": EMAIL}]}),
    ],
    ids=lambda answer: getattr(answer, "__name__", None) or f"{answer.status_code}-{answer.text[:30]}",
)
def test_any_other_answer_is_an_outage(supabase, caplog, answer):
    """Never a sign-in, never "wrong password", and nothing private in the log."""
    caplog.set_level(logging.DEBUG)
    provider = supabase(answer)
    for call in (lambda: provider.verify_password(EMAIL, PASSWORD), lambda: provider.find_user(EMAIL)):
        with pytest.raises(IdentityUnavailable) as error:
            call()
        assert error.value.__suppress_context__ or error.value.__context__ is None
    assert len(provider.requests) == 2, "no redirect was followed"
    assert "Supabase Auth" in caplog.text
    for private in (EMAIL, PASSWORD.get_secret_value(), KEY):
        assert private not in caplog.text


# Finding a person


def page(*emails: str | None) -> httpx2.Response:
    users = [
        {"id": str(uuid.uuid5(USER, email or "")), "email": email, "email_confirmed_at": "2026-12-26"}
        for email in emails
    ]
    return httpx2.Response(200, json={"users": users, "aud": "authenticated"})


def test_only_the_exact_email_counts(supabase):
    pages = {"1": page("a" + EMAIL, None, EMAIL + ".evil"), "2": page("Person@Example.com"), "3": page()}
    provider = supabase(lambda request: pages[request.url.params["page"]])
    assert provider.find_user(EMAIL) == Identity(uuid.uuid5(USER, "Person@Example.com"))
    assert provider.requests[0].url.params["filter"] == EMAIL


def test_an_account_whose_invitation_was_never_opened(supabase):
    user = {"id": str(USER), "email": EMAIL, "invited_at": "2026-12-26", "email_confirmed_at": None}
    provider = supabase(httpx2.Response(200, json={"users": [user]}))
    assert provider.find_user(EMAIL) == Identity(USER, pending=True)


def test_nobody_has_this_email(supabase):
    provider = supabase(lambda request: page("a" + EMAIL) if request.url.params["page"] == "1" else page())
    assert provider.find_user(EMAIL) is None


def test_a_search_that_never_ends_is_stopped(supabase):
    provider = supabase(page("a" + EMAIL))
    with pytest.raises(IdentityUnavailable):
        provider.find_user(EMAIL)
    assert len(provider.requests) == 20


# Emails of members


def test_accounts_leave_out_what_cannot_be_read(supabase):
    known, invited, deleted, broken, phone_only = (uuid.uuid4() for _ in range(5))
    answers = {
        known: httpx2.Response(200, json={"id": str(known), "email": EMAIL, "email_confirmed_at": "2026-12-26"}),
        invited: httpx2.Response(200, json={"id": str(invited), "email": "new@example.com"}),
        deleted: refusal(404, "user_not_found"),
        broken: refusal(500, "unexpected_failure"),
        phone_only: httpx2.Response(200, json={"id": str(phone_only), "email": ""}),
    }
    provider = supabase(lambda request: answers[uuid.UUID(request.url.path.rsplit("/", 1)[1])])
    found = provider.accounts(list(answers))
    assert found == {known: Account(EMAIL), invited: Account("new@example.com", pending=True)}
    assert EMAIL not in repr(found)
    assert provider.accounts([]) == {}


def test_a_slow_answer_does_not_hold_up_the_list(supabase, monkeypatch):
    monkeypatch.setattr("app.identity._ACCOUNTS_SECONDS", 0.2)
    release = threading.Event()
    slow = uuid.uuid4()

    def answer(request):
        if request.url.path.endswith(str(slow)):
            release.wait(5)
        return httpx2.Response(200, json={"email": EMAIL, "email_confirmed_at": "2026-12-26"})

    fast = uuid.uuid4()
    try:
        assert supabase(answer).accounts([slow, fast]) == {fast: Account(EMAIL)}
    finally:
        release.set()


# Which provider runs


def test_provider_follows_the_settings(environment):
    environment(APP_ENV="development")
    assert build_identity_provider(load_settings(env_file=None)) is None
    environment(APP_ENV="development", SUPABASE_URL="https://abc.supabase.co", SUPABASE_SECRET_KEY=KEY)
    provider = build_identity_provider(load_settings(env_file=None))
    assert isinstance(provider, SupabaseIdentityProvider)
    provider.close()


# Links to set a password. The answers are those of Supabase Auth v2.189.0, seen on 2026-12-26.

TOKEN = "ab" * 28


def link(user_id: object = USER) -> httpx2.Response:
    return httpx2.Response(200, json={"id": str(user_id), "email": EMAIL, "hashed_token": TOKEN, "email_otp": "123456"})


@pytest.mark.parametrize(("method", "kind"), [("password_link", "recovery"), ("invite", "invite")])
def test_a_link(supabase, method, kind):
    provider = supabase(link())
    made = getattr(provider, method)(EMAIL)
    assert (made.user_id, made.token) == (USER, TOKEN)
    assert TOKEN not in repr(made)
    [request] = provider.requests
    assert (request.method, request.url.path) == ("POST", "/auth/v1/admin/generate_link")
    assert json.loads(request.content) == {"type": kind, "email": EMAIL}


def test_no_link_without_an_account_and_none_during_an_outage(supabase, caplog):
    assert supabase(refusal(404, "user_not_found")).password_link(EMAIL) is None
    for answer in (refusal(422, "email_exists"), refusal(500, "unexpected_failure"), httpx2.Response(200, json={})):
        for method in ("password_link", "invite"):
            with pytest.raises(IdentityUnavailable):
                getattr(supabase(answer), method)(EMAIL)
    assert EMAIL not in caplog.text


def test_a_new_password(supabase):
    def answer(request):
        return signed_in() if request.url.path.endswith("/verify") else httpx2.Response(200, json={"id": str(USER)})

    provider = supabase(answer)
    changed = provider.set_password(TOKEN, PASSWORD)
    assert (changed.user_id, changed.email) == (USER, EMAIL)
    assert EMAIL not in repr(changed)
    verify, update = provider.requests
    assert json.loads(verify.content) == {"type": "email", "token_hash": TOKEN}
    assert (update.method, update.url.path) == ("PUT", f"/auth/v1/admin/users/{USER}")
    assert json.loads(update.content) == {"password": PASSWORD.get_secret_value()}


def test_a_token_that_is_used_up_changes_nothing(supabase):
    provider = supabase(refusal(403, "otp_expired"))
    assert provider.set_password(TOKEN, PASSWORD) is None
    assert len(provider.requests) == 1


def test_a_password_that_supabase_refuses(supabase, caplog):
    provider = supabase(
        lambda request: signed_in() if request.url.path.endswith("/verify") else refusal(422, "weak_password")
    )
    with pytest.raises(PasswordRefused):
        provider.set_password(TOKEN, PASSWORD)
    provider = supabase(lambda request: signed_in() if request.url.path.endswith("/verify") else refusal(500, "x"))
    with pytest.raises(IdentityUnavailable):
        provider.set_password(TOKEN, PASSWORD)
    assert TOKEN not in caplog.text
    assert PASSWORD.get_secret_value() not in caplog.text


# Links of Supabase's own emails. They are used up when they open, and end in an access token.


def access_token(*methods: str) -> str:
    claims = json.dumps({"sub": str(USER), "amr": [{"method": method, "timestamp": 1} for method in methods]})
    return ".".join(base64.urlsafe_b64encode(part.encode()).rstrip(b"=").decode() for part in ("{}", claims, "x"))


def supabase_with_a_session(request):
    if request.url.path.endswith("/logout"):
        return httpx2.Response(204)
    return httpx2.Response(200, json={"id": str(USER), "email": EMAIL})


def test_a_password_from_an_access_token(supabase):
    token = access_token("otp")
    provider = supabase(supabase_with_a_session)
    changed = provider.set_password(token, PASSWORD)
    assert (changed.user_id, changed.email) == (USER, EMAIL)
    who, update, end = provider.requests
    assert (who.method, who.url.path, who.headers["Authorization"]) == ("GET", "/auth/v1/user", f"Bearer {token}")
    assert (update.method, update.url.path) == ("PUT", f"/auth/v1/admin/users/{USER}")
    assert "Authorization" not in update.headers, "the person's token must not stand in for ours"
    assert (end.url.path, end.url.query, end.headers["Authorization"]) == (
        "/auth/v1/logout",
        b"scope=global",
        f"Bearer {token}",
    )


@pytest.mark.parametrize("methods", [("password",), ("otp", "password"), ()])
def test_only_a_token_from_a_link_sets_a_password(supabase, methods):
    provider = supabase(supabase_with_a_session)
    assert provider.set_password(access_token(*methods), PASSWORD) is None
    assert [request.method for request in provider.requests] == ["GET"]


@pytest.mark.parametrize(
    ("status", "code"), [(403, "bad_jwt"), (403, "session_not_found"), (401, "no_authorization"), (403, "user_banned")]
)
def test_an_access_token_that_is_over(supabase, status, code):
    provider = supabase(refusal(status, code))
    assert provider.set_password(access_token("otp"), PASSWORD) is None
    assert len(provider.requests) == 1


def test_trouble_with_an_access_token(supabase, caplog):
    token = access_token("otp")
    for answer in (refusal(500, "unexpected_failure"), httpx2.Response(200, json={"id": "no"})):
        with pytest.raises(IdentityUnavailable):
            supabase(answer).set_password(token, PASSWORD)

    def cannot_end(request):
        return refusal(500, "x") if request.url.path.endswith("/logout") else supabase_with_a_session(request)

    assert supabase(cannot_end).set_password(token, PASSWORD), "the password is saved by then"
    assert "may still work" in caplog.text
    assert token not in caplog.text
