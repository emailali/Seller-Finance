"""Sign-in, sessions and CSRF, through the real API and a real database."""

import re
import uuid

import pytest
from app.identity import Account, DevelopmentIdentityProvider
from app.main import create_app
from app.sessions import COOKIE
from app.settings import load_settings
from conftest import ORIGIN
from fastapi.testclient import TestClient
from pydantic import SecretStr

EMAIL = "person@example.com"
LOGIN = {"email": EMAIL, "password": f"correct {EMAIL}"}
CHANGES = [
    ("POST", "/v1/auth/logout", None),
    ("POST", "/v1/auth/logout-everywhere", None),
    ("PUT", "/v1/auth/organization", {"organization_id": str(uuid.uuid4())}),
    ("POST", "/v1/expenses", {}),
    ("PUT", f"/v1/expenses/{uuid.uuid4()}", {}),
    ("POST", "/v1/members", {"email": "x@example.com", "role": "viewer"}),
    ("DELETE", f"/v1/members/{uuid.uuid4()}", None),
    ("POST", f"/v1/members/{uuid.uuid4()}/invitation", None),
    ("PUT", "/v1/organization", {"name": "X"}),
    ("POST", "/v1/auth/organization", None),
]


def refused(response, status: int, text: str = "") -> None:
    assert response.status_code == status, response.text
    assert list(response.json()) == ["detail"]
    assert text in response.json()["detail"]


# Signing in


def test_sign_in_sets_a_safe_cookie(browser):
    response = browser().post("/v1/auth/login", json=LOGIN)
    assert response.status_code == 200
    cookie, *attributes = response.headers["set-cookie"].split("; ")
    assert cookie.startswith("__Host-session=")
    assert {item.lower() for item in attributes} == {"httponly", "secure", "samesite=lax", "path=/", "max-age=43200"}
    assert response.headers["cache-control"] == "no-store"
    assert cookie.split("=", 1)[1] not in response.text


def test_only_hashes_are_stored(owner, browser):
    person = browser()
    me = person.sign_in(EMAIL)
    raw = person.cookies[COOKIE]
    rows = owner.execute("select s::text from app.sessions s where user_id = %s", [me["user"]["id"]]).fetchall()
    assert len(rows) == 1
    assert raw not in rows[0][0]
    assert me["csrf_token"] not in rows[0][0]


def test_me(browser, provider):
    person = browser()
    person.sign_in(EMAIL)
    me = person.get("/v1/auth/me").json()
    assert me["user"] == {"id": str(provider.users[EMAIL])}
    assert [one["id"] for one in me["organizations"]] == [me["active_organization_id"]]


def test_email_is_not_case_sensitive(browser, provider):
    response = browser().post("/v1/auth/login", json=LOGIN | {"email": " Person@Example.COM "})
    assert response.status_code == 200
    assert list(provider.users) == [EMAIL]


def test_wrong_password_and_unknown_email_look_the_same(browser):
    browser().sign_in(EMAIL)
    answers = [
        browser().post("/v1/auth/login", json={"email": email, "password": "wrong"})
        for email in (EMAIL, "nobody@example.com")
    ]
    for response in answers:
        refused(response, 401, "not correct")
        assert "set-cookie" not in response.headers
    assert answers[0].json() == answers[1].json()


@pytest.mark.parametrize(
    "changes", [{"email": "nope"}, {"password": ""}, {"password": 5}, {"password": "p" * 257}, {"admin": True}], ids=str
)
def test_invalid_sign_in(browser, changes):
    response = browser().post("/v1/auth/login", json=LOGIN | changes)
    refused(response, 422)
    assert "p" * 20 not in response.text


def test_provider_outage_is_not_a_wrong_password(browser, provider):
    provider.down = True
    refused(browser().post("/v1/auth/login", json=LOGIN), 503, "try again")


def test_signing_in_again_ends_the_old_session(browser):
    person = browser()
    person.sign_in(EMAIL)
    old = person.cookies[COOKIE]
    person.sign_in(EMAIL)
    refused(browser().get("/v1/auth/me", headers={"Cookie": f"{COOKIE}={old}"}), 401)
    assert person.get("/v1/auth/me").status_code == 200


# Ending a session


@pytest.mark.parametrize("token", [None, "", "wrong", "x" * 5000])
def test_no_valid_session(browser, token):
    headers = {} if token is None else {"Cookie": f"{COOKIE}={token}"}
    refused(browser().get("/v1/auth/me", headers=headers), 401, "sign in")


def test_logout_ends_the_session_on_the_server(browser):
    person = browser()
    person.sign_in(EMAIL)
    stolen = person.cookies[COOKIE]
    response = person.post("/v1/auth/logout")
    assert response.status_code == 204
    assert COOKIE not in person.cookies
    refused(browser().get("/v1/auth/me", headers={"Cookie": f"{COOKIE}={stolen}"}), 401)


def test_logout_everywhere_ends_the_lost_laptop(browser):
    laptop, phone, colleague = browser(), browser(), browser()
    laptop.sign_in(EMAIL)
    phone.sign_in(EMAIL)
    colleague.sign_in("colleague@example.com")
    assert phone.post("/v1/auth/logout-everywhere").status_code == 204
    refused(laptop.get("/v1/auth/me"), 401)
    assert colleague.get("/v1/auth/me").status_code == 200


def test_expired_session(owner, browser):
    person = browser()
    user = person.sign_in(EMAIL)["user"]["id"]
    owner.execute(
        """update app.sessions set created_at = now() - interval '2 hours', expires_at = now() - interval '1 second'
           where user_id = %s""",
        [user],
    )
    refused(person.get("/v1/auth/me"), 401)


@pytest.mark.parametrize("name", ["SESSION_SECRET", "CSRF_SECRET"])
def test_changing_a_secret_ends_every_session(api, browser, provider, monkeypatch, name):
    person = browser()
    person.sign_in(EMAIL)
    monkeypatch.setenv(name, "another-secret-for-tests-only-0123456789")
    changed = create_app(load_settings(env_file=None), provider)
    changed.state.database.open()
    try:
        cookie = {"Cookie": f"{COOKIE}={person.cookies[COOKIE]}"}
        refused(TestClient(changed, base_url="https://testserver").get("/v1/auth/me", headers=cookie), 401)
    finally:
        changed.state.database.close()


# CSRF


@pytest.mark.parametrize(("method", "path", "body"), CHANGES)
@pytest.mark.parametrize("token", [None, "", "wrong", "\u00e9".encode("latin-1"), "other session"])
def test_change_needs_the_token_of_this_session(browser, owner_browser, method, path, body, token):
    headers = {}
    if token == "other session":
        headers["X-CSRF-Token"] = browser().sign_in("other@example.com")["csrf_token"]
    elif token is None:
        del owner_browser.headers["X-CSRF-Token"]
    else:
        headers["X-CSRF-Token"] = token
    refused(owner_browser.request(method, path, json=body, headers=headers), 403, "Reload")
    assert owner_browser.get("/v1/auth/me").status_code == 200


@pytest.mark.parametrize(("method", "path", "body"), [("POST", "/v1/auth/login", LOGIN), *CHANGES])
@pytest.mark.parametrize(
    "origin",
    [
        None,
        "null",
        "https://evil.example",
        f"{ORIGIN}.evil.example",
        f"{ORIGIN}/",
        "http://localhost:3001",
        "HTTP://LOCALHOST:3000",
    ],
)
def test_change_must_come_from_the_app(owner_browser, method, path, body, origin):
    if origin is None:
        del owner_browser.headers["Origin"]
    else:
        owner_browser.headers["Origin"] = origin
    refused(owner_browser.request(method, path, json=body), 403, "did not come from the app")


@pytest.mark.parametrize(
    "content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data", "application/jsonp", ""]
)
@pytest.mark.parametrize("path", ["/v1/auth/login", "/v1/members"])
def test_change_must_be_json(owner_browser, path, content_type):
    response = owner_browser.post(path, content='{"name": "X"}', headers={"Content-Type": content_type})
    refused(response, 415)


def test_body_without_a_content_type_is_refused(owner_browser):
    refused(owner_browser.post("/v1/members", content=b'{"role": "viewer"}'), 415)


def test_json_with_a_charset_is_accepted(browser):
    response = browser().post(
        "/v1/auth/login",
        content=b'{"email": "person@example.com", "password": "correct person@example.com"}',
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    assert response.status_code == 200


def test_token_can_be_read_again_after_a_reload(browser):
    person = browser()
    assert person.sign_in(EMAIL)["csrf_token"] == person.get("/v1/auth/me").json()["csrf_token"]


def test_browser_may_send_the_token_header(browser):
    response = browser().options(
        "/v1/members",
        headers={
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,idempotency-key,x-csrf-token",
        },
    )
    assert response.status_code == 200


# Set-up


def test_sign_in_is_off_without_a_provider(development):
    client = TestClient(create_app(development), headers={"Origin": ORIGIN})
    refused(client.post("/v1/auth/login", json=LOGIN), 503, "not set up")
    refused(client.get("/v1/auth/me"), 503, "not set up")


def test_development_provider_is_deterministic():
    provider = DevelopmentIdentityProvider(SecretStr("local-password"))
    first = provider.verify_password(EMAIL, SecretStr("local-password"))
    assert first == provider.verify_password(EMAIL, SecretStr("local-password")) == provider.find_user(EMAIL)
    assert first != provider.find_user("other@example.com")
    assert provider.verify_password(EMAIL, SecretStr("wrong")) is None
    assert provider.accounts([first.user_id, uuid.uuid4()]) == {first.user_id: Account(EMAIL)}


def test_every_endpoint_needs_a_session(api):
    """A new endpoint that forgets its session fails here."""
    public = {("GET", "/health"), ("GET", "/ready"), ("GET", "/health/cleanup")}
    public |= {("POST", f"/v1/{path}") for path in ("auth/login", "auth/password-link", "auth/password", "leads")}
    description = TestClient(api).get("/openapi.json").json()
    client = TestClient(api, base_url="https://testserver", headers={"Origin": ORIGIN})
    checked = 0
    for path, methods in description["paths"].items():
        for method, details in methods.items():
            if (method.upper(), path) not in public:
                takes_a_file = "application/octet-stream" in details.get("requestBody", {}).get("content", {})
                headers = {"Content-Type": "application/octet-stream"} if takes_a_file else {}
                response = client.request(method, re.sub(r"{\w+}", str(uuid.uuid4()), path), headers=headers)
                refused(response, 401, "sign in")
                checked += 1
    assert checked >= 16
