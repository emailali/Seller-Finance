"""Organizations, members and roles, through the real API and a real database."""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from app.errors import AppError
from app.sessions import STARTER_NAME, CurrentMember, CurrentOwner
from psycopg import sql
from psycopg_pool import PoolTimeout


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


def test_nobody_creates_a_second_organization_through_the_api(owner, browser, owner_browser, join):
    """Only someone without one gets one (D31)."""
    newcomer = browser()
    own = newcomer.sign_in("newcomer@example.com")["organizations"]
    before = owner.execute("select count(*) from app.organizations").fetchone()
    for person in (newcomer, owner_browser, join("accountant"), join("viewer")):
        refused(person.post("/v1/organizations", json={"name": "Mine"}), 404)
        assert person.post("/v1/auth/organization").status_code == 200
    assert owner.execute("select count(*) from app.organizations").fetchone() == before
    assert newcomer.get("/v1/auth/me").json()["organizations"] == own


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
    own = stranger.sign_in("stranger@example.com")["active_organization_id"]
    answers = [
        stranger.put("/v1/auth/organization", json={"organization_id": organization_id})
        for organization_id in (owner_browser.organization_id, str(uuid.uuid4()))
    ]
    for response in answers:
        refused(response, 404)
    assert answers[0].json() == answers[1].json()
    assert stranger.get("/v1/auth/me").json()["active_organization_id"] == own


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
    # Signing in still works, because the account exists. It leads to an empty organization of their own.
    again = browser()
    [own] = again.sign_in("accountant@example.com")["organizations"]
    assert (own["name"], own["role"]) == (STARTER_NAME, "owner") and own["id"] != owner_browser.organization_id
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


# Someone who has an account and no organization gets one of their own


def organizations_of(owner, user_id) -> list:
    return owner.execute(
        """select organization.id, organization.name, member.role from app.organization_members as member
           join app.organizations as organization on organization.id = member.organization_id
           where member.user_id = %s and member.removed_at is null""",
        [user_id],
    ).fetchall()


def test_the_first_sign_in_opens_an_organization_of_their_own(owner, browser, provider):
    me = browser().sign_in("newcomer@example.com")
    [mine] = me["organizations"]
    assert (mine["name"], mine["role"], me["active_organization_id"]) == (STARTER_NAME, "owner", mine["id"])
    assert events(owner, mine["id"]) == ["organization.created", "auth.signed_in"]
    [(details,)] = owner.execute(
        "select details from app.audit_events where organization_id = %s and event_type = 'organization.created'",
        [mine["id"]],
    )
    assert details == {"by": "first_sign_in"}
    for _ in range(2):
        assert browser().sign_in("newcomer@example.com")["organizations"] == [mine], "every later one opens the same"
    assert len(organizations_of(owner, provider.users["newcomer@example.com"])) == 1


def test_two_first_sign_ins_at_once_make_one_organization(owner, browser, provider):
    """Another transaction holds the lock until both wait for it, so neither of them has seen an organization."""
    user_id = provider.find_user("newcomer@example.com").user_id
    people = [browser() for _ in range(2)]
    waiting = "select count(*) from pg_locks where locktype = 'advisory' and not granted"
    with ThreadPoolExecutor(len(people)) as pool:
        with owner.transaction():
            owner.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"starter:{user_id}"])
            answers = [pool.submit(person.sign_in, "newcomer@example.com") for person in people]
            deadline = time.monotonic() + 5
            while owner.execute(waiting).fetchone() != (2,):
                assert time.monotonic() < deadline, "both sign-ins should wait here"
                time.sleep(0.02)
        organizations = {answer.result()["active_organization_id"] for answer in answers}
    assert organizations == {str(id_) for id_, *_ in organizations_of(owner, user_id)}
    assert len(organizations) == 1


def test_whoever_was_added_somewhere_gets_no_organization_of_their_own(owner, join, provider, owner_browser):
    me = join("viewer").get("/v1/auth/me").json()
    assert [item["id"] for item in me["organizations"]] == [owner_browser.organization_id]
    assert len(organizations_of(owner, provider.users["viewer@example.com"])) == 1


def test_someone_with_their_own_organization_can_be_added_to_another(browser, owner_browser, join):
    person = browser()
    own = person.sign_in("newcomer@example.com")["active_organization_id"]
    again = join("accountant", "newcomer@example.com")
    me = again.get("/v1/auth/me").json()
    assert (len(me["organizations"]), me["active_organization_id"]) == (2, None)
    for chosen, members in ((owner_browser.organization_id, 2), (own, 1)):
        assert again.put("/v1/auth/organization", json={"organization_id": chosen}).status_code == 200
        assert len(again.get("/v1/members").json()) == members


def test_nobody_is_signed_in_when_the_organization_cannot_be_made(owner, browser, provider, monkeypatch):
    def fail(*_, **__):
        raise PoolTimeout

    monkeypatch.setattr("app.sessions.record", fail)
    person = browser()
    response = person.post(
        "/v1/auth/login", json={"email": "newcomer@example.com", "password": "correct newcomer@example.com"}
    )
    assert (response.status_code, person.cookies.get("__Host-session")) == (503, None)
    user_id = provider.users["newcomer@example.com"]
    assert organizations_of(owner, user_id) == []
    assert owner.execute("select count(*) from app.sessions where user_id = %s", [user_id]).fetchone() == (0,)


def test_a_session_from_before_opens_one_too(owner, browser, provider):
    """Someone who was stuck without an organization while this was deployed."""
    person = browser()
    person.sign_in("newcomer@example.com")
    user_id = provider.users["newcomer@example.com"]
    with owner.transaction():
        owner.execute("alter table app.organization_members disable trigger user")
        owner.execute("update app.sessions set organization_id = null where user_id = %s", [user_id])
        owner.execute("update app.organization_members set removed_at = now() where user_id = %s", [user_id])
        owner.execute("alter table app.organization_members enable trigger user")
    assert person.get("/v1/auth/me").json()["organizations"] == []
    refused(person.get("/v1/members"), 409)
    refused(person.post("/v1/auth/organization", headers={"X-CSRF-Token": "wrong"}), 403)
    for _ in range(2):
        me = person.post("/v1/auth/organization").json()
        assert [item["id"] for item in me["organizations"]] == [me["active_organization_id"]]
        assert person.get("/v1/members").status_code == 200
    assert len(organizations_of(owner, user_id)) == 1


# The name


def test_an_owner_renames_the_organization(owner, owner_browser, join):
    assert owner_browser.put("/v1/organization", json={"name": " Mona's \n shop "}).status_code == 204
    assert owner_browser.get("/v1/auth/me").json()["organizations"][0]["name"] == "Mona's shop"
    assert events(owner, owner_browser.organization_id)[-1] == "organization.renamed"
    for name in ("", "   ", "x" * 121, "a\x00b", "a\x1bb"):
        refused(owner_browser.put("/v1/organization", json={"name": name}), 422)
    for role in ("accountant", "viewer"):
        refused(join(role).put("/v1/organization", json={"name": "Mine"}), 403)
    assert owner_browser.get("/v1/auth/me").json()["organizations"][0]["name"] == "Mona's shop"
