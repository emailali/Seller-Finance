"""Someone who was invited from the Supabase dashboard, from the link in that email to working in the app.

The whole API runs, with a small stand-in for Supabase Auth behind the real provider. It answers as v2.189.0 does.
"""

import base64
import json
import uuid

import httpx2
import pytest
from app.identity import SupabaseIdentityProvider
from app.sessions import COOKIE, STARTER_NAME
from pydantic import SecretStr
from test_expenses import create
from test_uploads import start

PASSWORD = "four plain words here"


class SupabaseAuth:
    def __init__(self) -> None:
        self.users: dict[str, dict] = {}  # by email
        self.passwords: dict[str, str] = {}  # by id
        self.links: dict[str, str] = {}  # token to email
        self.tokens: dict[str, str] = {}  # live access token to email

    def invite(self, email: str) -> str:
        """The button in the dashboard. Returns the token of the link in the email."""
        self.users.setdefault(email, {"id": str(uuid.uuid4()), "email": email, "email_confirmed_at": None})
        token = uuid.uuid4().hex
        self.links[token] = email
        return token

    def open_link(self, token: str) -> str | None:
        """Supabase uses the link up and leads to the app with an access token behind the #."""
        email = self.links.pop(token, None)
        if email is None:
            return None
        self.users[email]["email_confirmed_at"] = "2026-12-27T00:00:00Z"
        claims = {"sub": self.users[email]["id"], "amr": [{"method": "otp"}], "jti": uuid.uuid4().hex}
        parts = (json.dumps({"alg": "ES256"}), json.dumps(claims), "signature")
        access = ".".join(base64.urlsafe_b64encode(part.encode()).rstrip(b"=").decode() for part in parts)
        self.tokens[access] = email
        return access

    def answer(self, request: httpx2.Request) -> httpx2.Response:
        path, body = request.url.path.removeprefix("/auth/v1"), json.loads(request.content or "{}")
        bearer = request.headers.get("Authorization", "").removeprefix("Bearer ")
        by_id = {user["id"]: user for user in self.users.values()}
        if path == "/token":
            user = self.users.get(body["email"])
            if user is None or self.passwords.get(user["id"]) != body["password"]:
                return self._refuse(400, "invalid_credentials")
            return httpx2.Response(200, json={"access_token": "x", "user": user})
        if path in ("/user", "/logout"):
            if bearer not in self.tokens:
                return self._refuse(403, "session_not_found")
            if path == "/user":
                return httpx2.Response(200, json=self.users[self.tokens[bearer]])
            del self.tokens[bearer]
            return httpx2.Response(204)
        if path == "/admin/users":
            page = [user for user in self.users.values() if request.url.params["filter"] in user["email"]]
            return httpx2.Response(200, json={"users": page if request.url.params["page"] == "1" else []})
        user = by_id.get(path.removeprefix("/admin/users/"))
        if user is None:
            return self._refuse(404, "user_not_found")
        if request.method == "PUT":
            self.passwords[user["id"]] = body["password"]
        return httpx2.Response(200, json=user)

    @staticmethod
    def _refuse(status: int, code: str) -> httpx2.Response:
        return httpx2.Response(status, headers={"x-sb-error-code": code}, json={"error_code": code})


@pytest.fixture
def supabase_auth():
    return SupabaseAuth()


@pytest.fixture
def provider(supabase_auth):
    transport = httpx2.MockTransport(supabase_auth.answer)
    provider = SupabaseIdentityProvider("https://abc.supabase.co", SecretStr("sb_secret_test"), transport=transport)
    yield provider
    provider.close()


def choose_password(person, token):
    return person.post("/v1/auth/password", json={"token": token, "password": PASSWORD})


def sign_in(person, email, password=PASSWORD):
    response = person.post("/v1/auth/login", json={"email": email, "password": password})
    if response.status_code == 200:
        person.remember(response.json())
    return response


def arrive(browser, supabase_auth, email: str):
    person = browser()
    response = choose_password(person, supabase_auth.open_link(supabase_auth.invite(email)))
    assert response.status_code == 200, response.text
    person.me = person.remember(response.json()["me"])
    return person


def test_from_the_link_to_signing_in_again(browser, supabase_auth):
    access = supabase_auth.open_link(supabase_auth.invite("mona@example.com"))
    person = browser()
    me = person.remember(choose_password(person, access).json()["me"])
    [own] = me["organizations"]
    assert (own["name"], own["role"], me["active_organization_id"]) == (STARTER_NAME, "owner", own["id"])
    expense = create(person, description="First rent")["id"]
    assert choose_password(browser(), access).status_code == 410, "the link is used up"

    assert person.post("/v1/auth/logout").status_code == 204
    assert COOKIE not in person.cookies
    assert person.get("/v1/expenses").status_code == 401
    assert sign_in(person, "mona@example.com", "another password").status_code == 401
    assert sign_in(person, "mona@example.com").json()["organizations"] == [own]
    assert [entry["id"] for entry in person.get("/v1/expenses").json()["expenses"]] == [expense]


def test_two_invited_people_see_nothing_of_each_other(browser, supabase_auth):
    mona, ali = (arrive(browser, supabase_auth, email) for email in ("mona@example.com", "ali@example.com"))
    theirs = mona.me["active_organization_id"]
    assert theirs != ali.me["active_organization_id"]
    expense, upload = create(mona, description="Rent of Mona")["id"], start(mona)
    assert ali.put("/v1/auth/organization", json={"organization_id": theirs}).status_code == 404
    assert ali.get("/v1/expenses", headers={"X-Organization-Id": theirs}).json()["expenses"] == []
    assert ali.delete(f"/v1/expenses/{expense}").status_code == 404
    assert ali.get(f"/v1/uploads/{upload}").status_code == 404
    assert len(ali.get("/v1/members").json()) == 1
    assert len(mona.get("/v1/expenses").json()["expenses"]) == 1


def test_every_page_answers_in_a_new_organization(api, browser, supabase_auth):
    person = arrive(browser, supabase_auth, "mona@example.com")
    range_ = {"from": "2026-12-01", "to": "2026-12-31"}
    paths = [path for path, methods in api.openapi()["paths"].items() if "get" in methods and "{" not in path]
    paths += [f"/v1/exports/{kind}" for kind in ("statement-lines", "held-rows", "orders", "payouts", "products")]
    assert len(paths) > 15
    for path in paths:
        if path not in ("/ready", "/health", "/health/cleanup"):
            assert person.get(path, params=range_).status_code == 200, path


def test_someone_who_is_added_before_they_open_the_link_lands_there(browser, supabase_auth):
    owner = arrive(browser, supabase_auth, "owner@example.com")
    token = supabase_auth.invite("mona@example.com")
    owner_id = owner.me["active_organization_id"]
    assert owner.post("/v1/members", json={"email": "mona@example.com", "role": "accountant"}).status_code == 201
    person = browser()
    me = choose_password(person, supabase_auth.open_link(token)).json()["me"]
    assert [one["id"] for one in me["organizations"]] == [owner_id]
