"""The administrator command, run as a person would run it, on a real database."""

import uuid

import pytest
from app import admin
from app.errors import AppError
from app.identity import DevelopmentIdentityProvider, IdentityUnavailable
from app.settings import load_settings
from pydantic import SecretStr

PASSWORD = "local-password-only"


@pytest.fixture
def email() -> str:
    return f"founder-{uuid.uuid4().hex}@example.com"


@pytest.fixture
def run(environment, database_url, monkeypatch, capsys):
    """Returns the exit code, the output and the errors."""
    monkeypatch.setattr(admin, "load_settings", lambda: load_settings(env_file=None))

    def command(*arguments: str, reply: str | None = None, **changes: str):
        values = {"APP_ENV": "development", "DATABASE_URL": database_url, "DEV_LOGIN_PASSWORD": PASSWORD} | changes
        environment(**{name: value for name, value in values.items() if value})

        def answer(_: str) -> str:
            if reply is None:
                raise EOFError
            return reply

        monkeypatch.setattr("builtins.input", answer)
        code = admin.main(["create-organization", *arguments])
        printed = capsys.readouterr()
        return code, printed.out, printed.err

    return command


def user_id(email: str) -> uuid.UUID:
    return DevelopmentIdentityProvider(SecretStr(PASSWORD)).find_user(email).user_id


def saved(owner, email: str) -> list:
    return owner.execute(
        """select organization.id::text, organization.name, member.role
           from app.organization_members as member
           join app.organizations as organization on organization.id = member.organization_id
           where member.user_id = %s""",
        [user_id(email)],
    ).fetchall()


def test_creates_the_organization_and_its_owner(owner, run, email):
    code, out, err = run("--name", "  Example Trading ", "--owner-email", email.upper(), reply="yes")
    assert (code, err) == (0, "")
    assert "Environment:  development" in out
    ((organization_id, name, role),) = saved(owner, email)
    assert (name, role) == ("Example Trading", "owner")
    assert f"Created organization {organization_id}" in out
    events = owner.execute(
        "select event_type, actor_id, details from app.audit_events where organization_id = %s", [organization_id]
    ).fetchall()
    assert events == [("organization.created", user_id(email), {"by": "admin_command"})]


def test_the_owner_can_sign_in_and_work(browser, new_organization):
    organization_id = new_organization("Example Trading", "founder@example.com")
    me = browser().sign_in("founder@example.com")
    assert me["active_organization_id"] == organization_id
    assert me["organizations"] == [{"id": organization_id, "name": "Example Trading", "role": "owner"}]


@pytest.mark.parametrize("reply", ["no", "", "y", None])
def test_nothing_happens_without_a_yes(owner, run, email, reply):
    code, _, err = run("--name", "X", "--owner-email", email, reply=reply)
    assert code == 1
    assert "Nothing was created" in err
    assert saved(owner, email) == []


def test_yes_can_be_given_in_advance(owner, run, email):
    assert run("--name", "X", "--owner-email", email, "--yes")[0] == 0
    assert len(saved(owner, email)) == 1


def test_running_it_twice_creates_one(owner, run, email):
    assert run("--name", "Shop", "--owner-email", email, "--yes")[0] == 0
    code, _, err = run("--name", "SHOP", "--owner-email", email, "--yes")
    assert (code, "already owns" in err) == (1, True)
    assert len(saved(owner, email)) == 1
    assert run("--name", "Second shop", "--owner-email", email, "--yes")[0] == 0
    assert len(saved(owner, email)) == 2


@pytest.mark.parametrize(
    ("name", "address", "message"),
    [
        ("   ", "a@example.com", "Name is required"),
        ("x" * 201, "a@example.com", "Name must have at most 200"),
        ("a\0b", "a@example.com", "Name has a character"),
        ("X", "nobody", "Owner email must be an email address"),
    ],
)
def test_invalid_input(run, name, address, message):
    code, out, err = run("--name", name, "--owner-email", address, "--yes")
    assert (code, out) == (1, "")
    assert message in err


def test_unknown_person_and_outage(api, provider, new_organization):
    with pytest.raises(admin.AppError, match="Create the user in Supabase first"):
        new_organization("X", provider.unknown)
    provider.down = True
    with pytest.raises(admin.AppError, match="did not answer"):
        new_organization("X", "a@example.com")


def test_failed_audit_event_leaves_nothing_behind(owner, run, email, monkeypatch):
    def broken(*_, **__):
        raise admin.AppError("Broken on purpose.")

    monkeypatch.setattr(admin, "record", broken)
    assert run("--name", "X", "--owner-email", email, "--yes")[0] == 1
    assert saved(owner, email) == []


def test_set_up_problems_are_named_without_secrets(run, email):
    arguments = ("--name", "X", "--owner-email", email, "--yes")
    assert "sign-in provider first" in run(*arguments, DEV_LOGIN_PASSWORD="")[2]
    assert "SESSION_SECRET is required" in run(*arguments, APP_ENV="staging")[2]
    code, _, err = run(*arguments, DATABASE_URL="postgresql://app_backend:pass-word@127.0.0.1:1/postgres")
    assert (code, "database refused or did not answer" in err, "pass-word" in err) == (1, True, False)


def test_an_owner_without_an_account_is_invited(owner, database, provider, email):
    """The account and the organization exist before the email goes out, so its link always leads somewhere."""
    sent = []

    def invite(to, user_id, link, organization):
        (workspaces,) = owner.execute(
            "select count(*) from app.organization_members where user_id = %s", [user_id]
        ).fetchone()
        sent.append((to, link and provider.tokens[link.token], organization, workspaces))

    provider.unknown = email
    with pytest.raises(AppError, match="Create the user in Supabase first"):
        admin.create_organization(database, provider, "Example", email)
    assert provider.users == {}
    admin.create_organization(database, provider, "Example", email, invite)
    assert sent == [(email, email, "Example", 1)]
    admin.create_organization(database, provider, "Example", f"other-{email}", invite)
    assert sent[1:] == [(f"other-{email}", None, "Example", 1)], "someone who has an account needs no link"
    provider.pending.add(f"other-{email}")
    admin.create_organization(database, provider, "Second", f"other-{email}", invite)
    assert sent[2][1] == f"other-{email}", "except if they never chose a password"


def test_no_organization_when_the_account_cannot_be_made(owner, database, provider, email, monkeypatch):
    def refuse(_):
        raise IdentityUnavailable

    provider.unknown = email
    monkeypatch.setattr(provider, "invite", refuse)
    with pytest.raises(AppError, match="Nothing was created"):
        admin.create_organization(database, provider, email, email, lambda *_: None)
    assert owner.execute("select count(*) from app.organizations where name = %s", [email]).fetchone() == (0,)
