"""Organizations, members and roles, through the real API and a real database."""

import shlex
import uuid

import pytest
from app.errors import AppError
from app.issues import REQUESTS_PER_PERSON
from app.sessions import CurrentMember, CurrentOwner
from psycopg import sql
from test_leads import Mailbox


def refused(response, status: int, text: str = "") -> None:
    assert response.status_code == status, response.text
    assert text in response.json()["detail"]


def events(owner, organization_id: str) -> list:
    rows = owner.execute(
        "select event_type from app.audit_events where organization_id = %s order by created_at, event_type",
        [organization_id],
    )
    return [row[0] for row in rows]


def test_first_owner(owner, owner_browser, provider):
    me = owner_browser.get("/v1/auth/me").json()
    organization = {"id": owner_browser.organization_id, "name": "Test shop", "role": "owner"}
    assert me["organizations"] == [organization]
    assert me["active_organization_id"] == organization["id"]
    members = owner_browser.get("/v1/members").json()
    assert [(item["user_id"], item["role"]) for item in members] == [
        (str(provider.users["owner@example.com"]), "owner")
    ]
    assert events(owner, organization["id"]) == ["organization.created", "auth.signed_in"]


def test_nobody_creates_an_organization_through_the_api(owner, browser, owner_browser, join):
    """Organizations are set up by hand (D14), so the address does not exist for any role."""
    newcomer = browser()
    newcomer.sign_in("new'comer@example.com")
    before = owner.execute("select count(*) from app.organizations").fetchone()
    for person in (newcomer, owner_browser, join("accountant"), join("viewer")):
        refused(person.post("/v1/organizations", json={"name": "Mine"}), 404)
    assert owner.execute("select count(*) from app.organizations").fetchone() == before
    assert newcomer.get("/v1/auth/me").json()["organizations"] == []


def test_member_signs_straight_in_to_their_only_organization(owner_browser, join):
    me = join("accountant").get("/v1/auth/me").json()
    assert me["active_organization_id"] == owner_browser.organization_id
    assert [item["role"] for item in me["organizations"]] == ["accountant"]


def test_member_of_two_organizations_chooses(browser, owner_browser, join, new_organization):
    join("viewer", "both@example.com")
    second = new_organization("Second", "both@example.com")
    fresh = browser()
    me = fresh.sign_in("both@example.com")
    assert me["active_organization_id"] is None
    refused(fresh.get("/v1/members"), 409, "Choose an organization")
    for organization_id, role in ((second, "owner"), (owner_browser.organization_id, "viewer")):
        chosen = fresh.put("/v1/auth/organization", json={"organization_id": organization_id})
        assert chosen.json()["active_organization_id"] == organization_id
        assert role in [item["role"] for item in fresh.get("/v1/members").json()]


def test_cannot_choose_an_organization_of_others(browser, owner_browser):
    stranger = browser()
    stranger.sign_in("stranger@example.com")
    answers = [
        stranger.put("/v1/auth/organization", json={"organization_id": organization_id})
        for organization_id in (owner_browser.organization_id, str(uuid.uuid4()))
    ]
    for response in answers:
        refused(response, 404)
    assert answers[0].json() == answers[1].json()
    assert stranger.get("/v1/auth/me").json()["active_organization_id"] is None


def test_organization_id_from_the_client_is_ignored(browser, owner_browser, new_organization):
    stranger = browser()
    new_organization("Own", "stranger@example.com")
    stranger.sign_in("stranger@example.com")
    foreign = owner_browser.organization_id
    response = stranger.get(
        f"/v1/members?organization_id={foreign}",
        headers={"X-Organization-Id": foreign, "Cookie": f"organization={foreign}"},
    )
    # Setting Cookie by hand replaces the session cookie, so this is refused outright.
    refused(response, 401)
    response = stranger.get(f"/v1/members?organization_id={foreign}", headers={"X-Organization-Id": foreign})
    assert [item["role"] for item in response.json()] == ["owner"]
    assert response.json() != owner_browser.get("/v1/members").json()


# Members


def test_adding_a_member_twice(owner_browser, join):
    join("viewer")
    response = owner_browser.post("/v1/members", json={"email": "VIEWER@example.com", "role": "owner"})
    refused(response, 409, "already a member")


@pytest.mark.parametrize("body", [{"role": "admin"}, {"email": "x"}, {"organization_id": str(uuid.uuid4())}], ids=str)
def test_invalid_member(owner_browser, body):
    refused(owner_browser.post("/v1/members", json={"email": "x@example.com", "role": "viewer"} | body), 422)


def test_removed_member_is_out_at_once(owner, browser, owner_browser, join):
    person = join("accountant")
    assert person.get("/v1/members").status_code == 200
    assert owner_browser.delete(f"/v1/members/{person.user_id}").status_code == 204
    refused(person.get("/v1/members"), 401)
    # Signing in still works, because the account exists, but the organization is gone.
    again = browser()
    assert again.sign_in("accountant@example.com")["organizations"] == []
    refused(again.put("/v1/auth/organization", json={"organization_id": owner_browser.organization_id}), 404)
    assert len(owner_browser.get("/v1/members").json()) == 1
    assert events(owner, owner_browser.organization_id)[-1] == "member.removed"


def test_membership_is_checked_even_if_the_session_survived(owner, owner_browser, join):
    """Puts back a session that the removal ended, as if that step had failed."""
    person = join("accountant")
    owner_browser.delete(f"/v1/members/{person.user_id}")
    with owner.transaction():
        owner.execute("alter table app.sessions disable trigger user")
        owner.execute("update app.sessions set revoked_at = null where user_id = %s", [person.user_id])
        owner.execute("alter table app.sessions enable trigger user")
    refused(person.get("/v1/members"), 403, "no longer have access")
    assert person.get("/v1/auth/me").json()["active_organization_id"] is None


def test_removed_member_can_return_with_a_new_role(browser, owner_browser, join):
    person = join("accountant")
    owner_browser.delete(f"/v1/members/{person.user_id}")
    returned = join("viewer", "accountant@example.com")
    assert returned.user_id == person.user_id
    assert [item["role"] for item in returned.get("/v1/auth/me").json()["organizations"]] == ["viewer"]
    refused(person.get("/v1/members"), 401)


def test_last_owner_cannot_leave(owner, owner_browser, join, provider):
    me = provider.users["owner@example.com"]
    refused(owner_browser.delete(f"/v1/members/{me}"), 409, "at least one owner")
    assert "member.removed" not in events(owner, owner_browser.organization_id)
    join("owner", "second@example.com")
    assert owner_browser.delete(f"/v1/members/{me}").status_code == 204
    refused(owner_browser.get("/v1/members"), 401)


def test_removing_someone_who_is_not_a_member(owner, browser, owner_browser):
    stranger = browser()
    user_id = stranger.sign_in("stranger@example.com")["user"]["id"]
    refused(owner_browser.delete(f"/v1/members/{user_id}"), 404)
    assert "member.removed" not in events(owner, owner_browser.organization_id)


def test_adding_during_an_outage_adds_nobody(owner_browser, provider):
    provider.down = True
    refused(owner_browser.post("/v1/members", json={"email": "x@example.com", "role": "viewer"}), 503)
    assert len(owner_browser.get("/v1/members").json()) == 1


def test_adding_someone_without_an_account(owner_browser, provider):
    response = owner_browser.post("/v1/members", json={"email": provider.unknown, "role": "viewer"})
    refused(response, 404, "No account has this email")
    assert len(owner_browser.get("/v1/members").json()) == 1


def test_member_list_shows_current_emails(owner, owner_browser, join, provider):
    viewer = join("viewer")
    assert [item["email"] for item in viewer.get("/v1/members").json()] == ["owner@example.com", "viewer@example.com"]
    provider.users["new@example.com"] = provider.users.pop("viewer@example.com")
    assert [item["email"] for item in viewer.get("/v1/members").json()] == ["owner@example.com", "new@example.com"]


def test_member_list_works_without_emails(owner_browser, join, provider):
    join("viewer")
    provider.down = True
    members = owner_browser.get("/v1/members").json()
    assert [(item["email"], item["role"]) for item in members] == [(None, "owner"), (None, "viewer")]


def test_no_email_is_stored(owner, owner_browser, join):
    """Looks through every text and JSON column of every table in the app schema."""
    join("viewer", "very-unusual-address@example.com")
    columns = owner.execute(
        """select table_name, column_name from information_schema.columns
           join information_schema.tables using (table_schema, table_name)
           where table_schema = 'app' and table_type = 'BASE TABLE'"""
    ).fetchall()
    assert len(columns) > 100
    for table, column in columns:
        query = sql.SQL("select count(*) from app.{} where {}::text ilike '%very-unusual-address%'")
        found = owner.execute(query.format(sql.Identifier(table), sql.Identifier(column))).fetchone()
        assert found == (0,), f"{table}.{column}"


# Roles


@pytest.mark.parametrize(("role", "message"), [("accountant", "Only an owner"), ("viewer", "not change it")])
def test_only_an_owner_manages_members(owner_browser, join, role, message):
    person = join(role)
    assert person.get("/v1/members").status_code == 200
    refused(person.post("/v1/members", json={"email": "x@example.com", "role": "viewer"}), 403, message)
    refused(person.delete(f"/v1/members/{person.user_id}"), 403, message)
    assert len(owner_browser.get("/v1/members").json()) == 2


@pytest.mark.parametrize(
    ("role", "read", "write", "manage"),
    [("owner", 200, 200, 200), ("accountant", 200, 200, 403), ("viewer", 200, 403, 403)],
)
def test_guards_for_later_endpoints(api, join, role, read, write, manage):
    @api.get("/test/read")
    def _read(member: CurrentMember) -> str:
        return member.role

    @api.api_route("/test/write", methods=["POST", "PUT", "PATCH", "DELETE"])
    def _write(member: CurrentMember) -> str:
        return member.role

    @api.get("/test/manage")
    def _manage(owner: CurrentOwner) -> str:
        return owner.role

    person = join(role, "tested@example.com")
    assert person.get("/test/read").status_code == read
    assert {person.request(method, "/test/write").status_code for method in ("POST", "PUT", "PATCH", "DELETE")} == {
        write
    }
    assert person.get("/test/manage").status_code == manage


def test_role_change_works_on_the_next_request(owner, join):
    person = join("accountant")
    owner.execute("update app.organization_members set role = 'viewer' where user_id = %s", [person.user_id])
    refused(person.post("/v1/members", json={"email": "x@example.com", "role": "viewer"}), 403, "not change it")


def test_error_in_an_endpoint_undoes_its_work(api, owner, owner_browser):
    @api.post("/test/half")
    def _half(member: CurrentMember) -> None:
        with member.transaction() as connection:
            connection.execute(
                "insert into app.products (organization_id, sku) values (%s, 'HALF')", [member.organization_id]
            )
            raise AppError("Stopped.")

    refused(owner_browser.post("/test/half"), 400, "Stopped")
    saved = owner.execute(
        "select count(*) from app.products where organization_id = %s", [owner_browser.organization_id]
    ).fetchone()[0]
    assert saved == 0


# Someone who has an account and no organization asks for one


@pytest.fixture
def mailbox(api):
    box = Mailbox(api)
    yield box
    api.state.mail = None


@pytest.fixture
def newcomer(browser):
    person = browser()
    person.sign_in("new'comer@example.com")
    return person


def request_organization(person, name="Mona's shop; rm -rf / $(id)"):
    return person.post("/v1/organization-requests", json={"name": name})


def test_a_request_reaches_the_product_owner_and_creates_nothing(owner, mailbox, newcomer):
    before = owner.execute("select count(*) from app.organizations").fetchone()
    response = request_organization(newcomer)
    assert (response.status_code, response.json()) == (202, {"requested": True})
    [(sent, _)] = mailbox.sent
    assert (sent["to"], sent["reply_to"]) == (["owner@example.com"], "new'comer@example.com")
    [command] = [line for line in sent["text"].splitlines() if line.startswith("python -m app.admin")]
    assert shlex.split(command)[3:] == [
        "create-organization",
        "--name=Mona's shop; rm -rf / $(id)",
        "--owner-email=new'comer@example.com",
    ], "whoever pastes it into a shell runs one command and nothing that the person typed"
    assert owner.execute("select count(*) from app.organizations").fetchone() == before
    assert newcomer.get("/v1/auth/me").json()["organizations"] == []


def test_a_name_stays_on_one_line(mailbox, newcomer):
    assert request_organization(newcomer, "Shop\nEmail: someone@else.example").status_code == 202
    assert "Business: Shop Email: someone@else.example\n" in mailbox.sent[0][0]["text"]
    for name in ("", "   ", "x" * 121, "a\x00b", "a\x1bb"):
        assert request_organization(newcomer, name).status_code == 422


def test_who_may_ask_for_an_organization(mailbox, browser, owner_browser, newcomer):
    refused(request_organization(owner_browser), 409, "already have a workspace")
    refused(request_organization(browser()), 401)
    response = newcomer.post("/v1/organization-requests", json={"name": "X"}, headers={"X-CSRF-Token": "wrong"})
    refused(response, 403)
    assert mailbox.sent == []


def test_requests_have_a_limit(mailbox, newcomer, browser):
    for _ in range(REQUESTS_PER_PERSON):
        assert request_organization(newcomer).status_code == 202
    refused(request_organization(newcomer), 429, "asked for a workspace already")
    other = browser()
    other.sign_in("other-newcomer@example.com")
    assert request_organization(other).status_code == 202


def test_a_request_that_does_not_go_out_is_not_called_sent(mailbox, newcomer, provider, api):
    mailbox.status = 403
    refused(request_organization(newcomer), 503, "was not sent")
    provider.down, mailbox.status = True, 200
    refused(request_organization(newcomer), 503)
    assert len(mailbox.sent) == 1


def test_a_request_without_an_email_service(newcomer):
    refused(request_organization(newcomer), 503, "email is not set up")
