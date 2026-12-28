"""Settings and connections for the backend tests. Tests that use a database need TEST_DATABASE_URL."""

import os
import uuid

import psycopg
import pytest
from app import lines
from app.admin import create_organization
from app.database import Database
from app.identity import Account, Identity, IdentityUnavailable, PasswordLink, PasswordRefused, PasswordSet
from app.main import create_app
from app.raw_files import LocalRawFiles
from app.settings import Settings, load_settings
from fastapi.testclient import TestClient
from pydantic import SecretStr
from support import backend_url, local_owner_url, seed_tenant

VARIABLES = [name.upper() for name in Settings.model_fields] + ["MIGRATION_DATABASE_URL"]


@pytest.fixture
def environment(monkeypatch):
    """Replaces every backend variable, so the tests never read the real environment or a .env file."""

    def replace(**values: str) -> None:
        for name in VARIABLES:
            monkeypatch.delenv(name, raising=False)
        for name, value in values.items():
            monkeypatch.setenv(name, value)

    replace()
    return replace


@pytest.fixture
def development(environment) -> Settings:
    environment(APP_ENV="development", ALLOWED_ORIGINS="http://localhost:3000")
    return load_settings(env_file=None)


@pytest.fixture(scope="session")
def owner():
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("TEST_DATABASE_URL is not set")
    with psycopg.connect(local_owner_url(), autocommit=True) as connection:
        yield connection


@pytest.fixture(scope="session")
def database_url(owner) -> str:
    return backend_url(owner, local_owner_url())


@pytest.fixture(scope="session")
def database(database_url):
    """One pooled connection, so each test reuses the connection of the one before it."""
    database = Database(SecretStr(database_url), max_size=1, timeout=2)
    database.open()
    yield database
    database.close()


@pytest.fixture(scope="session")
def org_a(owner):
    return seed_tenant(owner, "Backend organization A")


@pytest.fixture(scope="session")
def org_b(owner):
    return seed_tenant(owner, "Backend organization B")


ORIGIN = "http://localhost:3000"


class FakeIdentityProvider:
    """Every password is "correct" plus the email. `down` acts out an outage, and `unknown` has no account."""

    def __init__(self) -> None:
        self.users: dict[str, uuid.UUID] = {}
        self.unknown = "unknown@example.com"
        self.down = False
        self.asked: list[tuple[str, str | None]] = []
        self.tokens: dict[str, str] = {}
        self.passwords: dict[str, str] = {}
        self.pending: set[str] = set()  # accounts that never opened a link

    def verify_password(self, email: str, password: SecretStr, client_ip: str | None = None) -> Identity | None:
        self.asked.append((email, client_ip))
        if self.down:
            raise IdentityUnavailable
        return (
            self.find_user(email)
            if password.get_secret_value() == self.passwords.get(email, f"correct {email}")
            else None
        )

    def find_user(self, email: str) -> Identity | None:
        if self.down:
            raise IdentityUnavailable
        if email == self.unknown:
            return None
        return Identity(self.users.setdefault(email, uuid.uuid4()), pending=email in self.pending)

    def accounts(self, user_ids) -> dict[uuid.UUID, Account]:
        if self.down:
            return {}
        return {id_: Account(email, email in self.pending) for email, id_ in self.users.items() if id_ in user_ids}

    def password_link(self, email: str) -> PasswordLink | None:
        identity = self.find_user(email)
        return self._link(email, identity.user_id) if identity else None

    def invite(self, email: str) -> PasswordLink:
        if self.down:
            raise IdentityUnavailable
        self.unknown = ""
        self.pending.add(email)
        return self._link(email, self.users.setdefault(email, uuid.uuid4()))

    def _link(self, email: str, user_id: uuid.UUID) -> PasswordLink:
        token = uuid.uuid4().hex * 2
        self.tokens[token] = email
        return PasswordLink(user_id, token)

    def set_password(self, token: str, password: SecretStr) -> PasswordSet | None:
        if self.down:
            raise IdentityUnavailable
        email = self.tokens.pop(token, None)
        if email is None:
            return None
        self.pending.discard(email)
        if password.get_secret_value() == "easy to guess":
            raise PasswordRefused
        self.passwords[email] = password.get_secret_value()
        return PasswordSet(self.users[email], email)


class Browser(TestClient):
    """One person's browser. It keeps the cookie, and sends the origin and the CSRF token as the frontend will."""

    def sign_in(self, email: str) -> dict:
        response = self.post("/v1/auth/login", json={"email": email, "password": f"correct {email}"})
        assert response.status_code == 200, response.text
        return self.remember(response.json())

    def remember(self, me: dict) -> dict:
        self.headers["X-CSRF-Token"] = me["csrf_token"]
        return me


@pytest.fixture
def provider() -> FakeIdentityProvider:
    return FakeIdentityProvider()


@pytest.fixture
def raw_folder(tmp_path):
    """Where uploaded files are kept during one test."""
    return tmp_path / "raw"


@pytest.fixture
def api(environment, database_url, provider, raw_folder):
    environment(
        APP_ENV="development",
        DATABASE_URL=database_url,
        SESSION_SECRET="session-secret-for-tests-only-0123456789",
        CSRF_SECRET="csrf-secret-for-tests-only-0123456789abc",
        ALLOWED_ORIGINS=ORIGIN,
    )
    app = create_app(load_settings(env_file=None), provider, LocalRawFiles(raw_folder))
    app.state.database.open()
    yield app
    app.state.database.close()


@pytest.fixture
def browser(api):
    """Opens a new browser. The address is https, because the cookie is Secure."""
    return lambda: Browser(api, base_url="https://testserver", headers={"Origin": ORIGIN})


@pytest.fixture
def new_organization(api, provider):
    """What an administrator does. Returns the id."""

    def create(name: str, owner_email: str) -> str:
        return str(create_organization(api.state.database, provider, name, owner_email))

    return create


@pytest.fixture
def owner_browser(browser, new_organization):
    """The first owner of a new organization, signed in."""
    person = browser()
    person.organization_id = new_organization("Test shop", "owner@example.com")
    person.sign_in("owner@example.com")
    return person


@pytest.fixture
def join(browser, owner_browser):
    """Adds a member to the organization of owner_browser and signs them in."""

    def add(role: str, email: str | None = None) -> Browser:
        email = email or f"{role}@example.com"
        added = owner_browser.post("/v1/members", json={"email": email, "role": role})
        assert added.status_code == 201, added.text
        person = browser()
        person.user_id = added.json()["user_id"]
        person.sign_in(email)
        return person

    return add


@pytest.fixture
def held_as_before(monkeypatch):
    """Rows as they were held before 2026-12-27: with a label that the app does not know. Such rows are still saved."""
    done = lines._Row.done

    def hold(row, *found, **more):
        if any(one.line_type == "unmapped" and one.name != lines.UNEXPLAINED for one in found):
            return done(row, reason="unknown_line_type", name=found[-1].name)
        return done(row, *found, **more)

    monkeypatch.setattr(lines._Row, "done", hold)
