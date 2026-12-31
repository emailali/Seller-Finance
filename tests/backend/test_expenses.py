"""Expenses through the real API and a real database."""

import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta

import psycopg
import pytest
from support import uae_today

PATH = "/v1/expenses"
TODAY = uae_today()
ENTRY = {
    "amount": "1250.50",
    "description": "Office rent",
    "date": TODAY.isoformat(),
    "category": "Rent",
    "note": "",
    "treatment": "operating",
    "currency": "AED",
}
ZERO_TOTALS = {
    "actual_operating_total": "0.00",
    "actual_excluded_inventory_total": "0.00",
    "upcoming_operating_total": "0.00",
    "upcoming_excluded_inventory_total": "0.00",
}


def post(person, key: str | None = None, **changes):
    # json.dumps writes a lone surrogate as an escape, so the server really receives it.
    headers = {"Idempotency-Key": key or uuid.uuid4().hex, "Content-Type": "application/json"}
    return person.post(PATH, content=json.dumps(ENTRY | changes), headers=headers)


def create(person, **changes) -> dict:
    response = post(person, **changes)
    assert response.status_code == 201, response.text
    return response.json()


def put(person, entry: dict, **changes):
    """Sends what the frontend's edit form holds, plus the version."""
    body = {name: entry[name] for name in ENTRY} | {"version": entry["version"]} | changes
    return person.put(f"{PATH}/{entry['id']}", json={name: value for name, value in body.items() if value is not ...})


def entries(person) -> list[dict]:
    return person.get(PATH).json()["expenses"]


def refused(response, status: int, text: str = "") -> None:
    assert response.status_code == status, response.text
    assert list(response.json()) == ["detail"]
    assert text in response.json()["detail"]


def history(owner, entry: dict) -> list[tuple]:
    return owner.execute(
        """select version, action, actor_id::text, snapshot from app.expense_revisions
           where expense_id = %s order by version""",
        [entry["id"]],
    ).fetchall()


def reverse(person, entry: dict, key: str | None = None, **body):
    """Sends no body unless one is given."""
    options = {"json": body} if body else {}
    return person.post(f"{PATH}/{entry['id']}/reverse", headers={"Idempotency-Key": key or uuid.uuid4().hex}, **options)


def reversed_by(person, entry: dict, **body) -> dict:
    response = reverse(person, entry, **body)
    assert response.status_code == 201, response.text
    return response.json()


def delete(person, entry: dict):
    return person.delete(f"{PATH}/{entry['id']}")


def deleted(person, entry: dict) -> None:
    response = delete(person, entry)
    assert (response.status_code, response.content) == (204, b""), response.text


def restore(person, entry: dict):
    return person.post(f"{PATH}/{entry['id']}/restore")


def totals(person) -> dict:
    return person.get(PATH).json()["totals"]


def day(offset: int) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


@contextmanager
def someone_else_first(owner, entry: dict):
    """Holds the lock on an entry, so that a request waits. `work(statement)` then runs in the other transaction."""
    with psycopg.connect(owner.info.dsn, password=owner.info.password) as other, ThreadPoolExecutor(1) as pool:
        other.execute("select from app.expenses where id = %s for update", [entry["id"]])
        other.execute(
            "select set_config('app.user_id', created_by::text, true) from app.expenses where id = %s", [entry["id"]]
        )

        def start(request, *arguments):
            waiting = pool.submit(request, *arguments)
            for _ in range(500):
                blocked = owner.execute(
                    "select count(*) from pg_stat_activity where %s = any(pg_blocking_pids(pid))",
                    [other.info.backend_pid],
                ).fetchone()[0]
                if blocked:
                    return waiting
                threading.Event().wait(0.01)
            raise AssertionError("The request did not wait for the lock")

        yield other, start


REVERSE_SQL = """
insert into app.expenses (organization_id, amount, vat_amount, description, expense_date, category, treatment,
                          currency, reversal_of, idempotency_key, request_hash)
select organization_id, -amount, -vat_amount, description, expense_date, category, treatment,
       currency, id, gen_random_uuid()::text, request_hash
from app.expenses where id = %s"""
DELETE_SQL = "update app.expenses set deleted_at = now(), version = version + 1 where id = %s"


# Create and list


def test_empty_list(owner_browser):
    assert owner_browser.get(PATH).json() == {"currency": "AED", "expenses": [], "totals": ZERO_TOTALS}


def test_create_and_list(owner_browser):
    created = create(owner_browser, vat_amount="59.55")
    assert created == ENTRY | {
        "id": created["id"],
        "vat_amount": "59.55",
        "reversal_of": None,
        "is_scheduled": False,
        "version": 1,
        "created_at": created["created_at"],
        "is_sample": False,
    }
    assert created["created_at"].endswith("Z")
    assert entries(owner_browser) == [created]


def test_newest_entry_comes_first(owner_browser):
    ids = [create(owner_browser, description=str(number))["id"] for number in range(3)]
    assert [entry["id"] for entry in entries(owner_browser)] == ids[::-1]


def test_text_is_kept_as_entered(owner_browser):
    created = create(
        owner_browser,
        description="  \u0625\u064a\u062c\u0627\u0631 =1+1 <b>'; --  ",
        note=" line 1\nline 2 \U0001f600 ",
    )
    assert created["description"] == "\u0625\u064a\u062c\u0627\u0631 =1+1 <b>'; --"
    assert created["note"] == " line 1\nline 2 \U0001f600 "


def test_vat_is_never_inferred(owner_browser):
    assert create(owner_browser, amount="105.00")["vat_amount"] is None
    assert create(owner_browser, amount="105.00", vat_amount="0")["vat_amount"] == "0.00"
    assert create(owner_browser, amount="105.00", vat_amount="105.00")["vat_amount"] == "105.00"


@pytest.mark.parametrize(
    ("changes", "text"),
    [
        ({"amount": "10.005"}, "two decimal places"),
        ({"amount": 10.5}, "written as text"),
        ({"amount": 10}, "written as text"),
        ({"amount": "1e3"}, "written as text"),
        ({"amount": "NaN"}, "written as text"),
        ({"amount": "Infinity"}, "written as text"),
        ({"amount": "0.00"}, "above zero"),
        ({"amount": "-5.00"}, "above zero"),
        ({"amount": "1000000000000.00"}, "12 digits"),
        ({"vat_amount": "10.005"}, "Vat amount must have at most"),
        ({"vat_amount": 1.5}, "written as text"),
        ({"vat_amount": "-1.00"}, "not be negative"),
        ({"vat_amount": "1250.51"}, "must not be more than the amount"),
        ({"treatment": None}, "Treatment must be one of"),
        ({"treatment": "maybe"}, "Treatment must be one of"),
        ({"category": "Food"}, "Category must be one of"),
        ({"date": "2026-02-30"}, "Date"),
        ({"date": "23/12/2026"}, "must be a date such as"),
        ({"date": "2026-12-23T00:00:00"}, "must be a date such as"),
        ({"date": 20000}, "must be a date such as"),
        ({"description": " "}, "Description is required"),
        ({"description": "x" * 201}, "at most 200"),
        ({"description": "a\0b"}, "cannot be saved"),
        ({"note": "x" * 501}, "at most 500"),
        ({"note": "a\ud800b"}, "Note is not valid"),
        ({"is_sample": True}, "not a known field"),
        ({"organization_id": str(uuid.uuid4())}, "not a known field"),
        ({"reversal_of": str(uuid.uuid4())}, "not a known field"),
    ],
    ids=lambda value: ascii(value)[:40],
)
def test_invalid_entry_is_refused(owner_browser, changes, text):
    refused(post(owner_browser, **changes), 422, text)
    assert entries(owner_browser) == []


@pytest.mark.parametrize("name", ["treatment", "amount", "description", "date", "category"])
def test_nothing_is_guessed(owner_browser, name):
    body = {key: value for key, value in ENTRY.items() if key != name}
    response = owner_browser.post(PATH, json=body, headers={"Idempotency-Key": uuid.uuid4().hex})
    refused(response, 422, f"{name.capitalize()} is required")


# Totals and scheduled entries


def test_totals_keep_the_four_groups_apart(owner_browser):
    tomorrow = (TODAY + timedelta(days=1)).isoformat()
    create(owner_browser, amount="0.10")
    create(owner_browser, amount="0.20")
    create(owner_browser, amount="1000.00", treatment="excluded_inventory")
    create(owner_browser, amount="8500.00", date=tomorrow)
    create(owner_browser, amount="70.00", date=tomorrow, treatment="excluded_inventory")
    reverse(owner_browser, create(owner_browser, amount="33.33"))
    delete(owner_browser, create(owner_browser, amount="44.44"))
    listed = owner_browser.get(PATH).json()
    assert listed["totals"] == {
        "actual_operating_total": "0.30",
        "actual_excluded_inventory_total": "1000.00",
        "upcoming_operating_total": "8500.00",
        "upcoming_excluded_inventory_total": "70.00",
    }
    assert len(listed["expenses"]) == 7
    assert {entry["is_scheduled"] for entry in listed["expenses"] if entry["date"] == tomorrow} == {True}
    assert {entry["is_scheduled"] for entry in listed["expenses"] if entry["date"] != tomorrow} == {False}


def test_total_larger_than_one_amount(owner_browser):
    for _ in range(3):
        create(owner_browser, amount="999999999999.99")
    assert owner_browser.get(PATH).json()["totals"]["actual_operating_total"] == "2999999999999.97"


@pytest.mark.parametrize(("days", "scheduled"), [(-1, False), (0, False), (1, True), (400, True)])
def test_scheduled_follows_the_uae_date(owner_browser, days, scheduled):
    created = create(owner_browser, date=(TODAY + timedelta(days=days)).isoformat())
    assert created["is_scheduled"] is scheduled


def test_scheduled_entry_joins_the_actuals_when_its_date_arrives(owner_browser):
    entry = create(owner_browser, date=(TODAY + timedelta(days=1)).isoformat())
    changed = put(owner_browser, entry, date=TODAY.isoformat()).json()
    assert changed["is_scheduled"] is False
    totals = owner_browser.get(PATH).json()["totals"]
    assert totals == ZERO_TOTALS | {"actual_operating_total": "1250.50"}


def test_period_narrows_the_actual_totals_only(owner_browser):
    create(owner_browser, amount="1.00", date=day(-10))
    create(owner_browser, amount="2.00", date=day(-5))
    create(owner_browser, amount="4.00", date=day(-1))
    create(owner_browser, amount="8.00", date=day(-5), treatment="excluded_inventory")
    create(owner_browser, amount="16.00", date=day(5))
    create(owner_browser, amount="32.00", date=day(5), treatment="excluded_inventory")

    def ask(**period) -> tuple:
        body = owner_browser.get(PATH, params=period).json()
        assert len(body["expenses"]) == 6
        assert body["totals"]["upcoming_operating_total"] == "16.00"
        assert body["totals"]["upcoming_excluded_inventory_total"] == "32.00"
        return body["totals"]["actual_operating_total"], body["totals"]["actual_excluded_inventory_total"]

    assert ask() == ("7.00", "8.00")
    assert ask(**{"from": day(-10), "to": day(-5)}) == ("3.00", "8.00")
    assert ask(**{"from": day(-5), "to": day(-5)}) == ("2.00", "8.00")
    assert ask(**{"from": day(-4)}) == ("4.00", "0.00")
    assert ask(to=day(-6)) == ("1.00", "0.00")
    assert ask(**{"from": day(-20), "to": day(-11)}) == ("0.00", "0.00")
    # A period that reaches past today still leaves scheduled entries out.
    assert ask(**{"from": day(-1), "to": day(30)}) == ("4.00", "0.00")


def test_reversal_counts_in_the_period_of_its_own_date(owner_browser):
    entry = create(owner_browser, date=day(-40))
    reversed_by(owner_browser, entry)
    before = owner_browser.get(PATH, params={"from": day(-40), "to": day(-1)}).json()["totals"]
    after = owner_browser.get(PATH, params={"from": day(0), "to": day(0)}).json()["totals"]
    assert (before["actual_operating_total"], after["actual_operating_total"]) == ("1250.50", "-1250.50")


@pytest.mark.parametrize(
    ("period", "text"),
    [
        ({"from": "2026-12-02", "to": "2026-12-01"}, "must not be after"),
        ({"from": "01/12/2026"}, "From must be a date"),
        ({"to": "2026-02-30"}, "To must be a date"),
        ({"to": "20000"}, "To must be a date"),
        ({"from": ""}, "From must be a date"),
    ],
    ids=str,
)
def test_invalid_period(owner_browser, period, text):
    refused(owner_browser.get(PATH, params=period), 422, text)


# Idempotency


def test_retry_returns_the_same_entry(owner, owner_browser):
    first = post(owner_browser, "retry-key-1")
    again = post(owner_browser, "retry-key-1")
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json() == first.json()
    assert len(entries(owner_browser)) == 1
    assert len(history(owner, first.json())) == 1


def test_retry_matches_the_meaning_and_not_the_spelling(owner_browser):
    first = post(owner_browser, "retry-key-1", amount="100", description="Rent")
    again = post(owner_browser, "retry-key-1", amount="100.00", description=" Rent ")
    assert again.status_code == 200
    assert again.json() == first.json()


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": "1250.51"},
        {"vat_amount": "1.00"},
        {"description": "Other"},
        {"date": "2026-01-01"},
        {"category": "Other"},
        {"note": "x"},
        {"treatment": "excluded_inventory"},
    ],
    ids=str,
)
def test_same_key_with_other_details_is_refused(owner_browser, changes):
    first = post(owner_browser, "retry-key-1").json()
    refused(post(owner_browser, "retry-key-1", **changes), 409, "different details")
    assert entries(owner_browser) == [first]


def test_late_retry_shows_the_entry_as_it_is_now(owner_browser):
    entry = post(owner_browser, "retry-key-1").json()
    changed = put(owner_browser, entry, amount="5.00").json()
    again = post(owner_browser, "retry-key-1")
    assert (again.status_code, again.json()) == (200, changed)


def test_late_retry_does_not_bring_back_a_deleted_entry(owner_browser):
    deleted(owner_browser, post(owner_browser, "retry-key-1").json())
    refused(post(owner_browser, "retry-key-1"), 409, "deleted")
    assert entries(owner_browser) == []


def test_two_organizations_may_use_the_same_key(browser, owner_browser, new_organization):
    other = browser()
    new_organization("Other", "other@example.com")
    other.sign_in("other@example.com")
    assert post(owner_browser, "shared-key-1").status_code == 201
    assert post(other, "shared-key-1", amount="7.00").status_code == 201
    assert [entry["amount"] for entry in entries(other)] == ["7.00"]


@pytest.mark.parametrize("key", [None, "", "short", "k" * 201, "has a space", "quote'key"])
def test_invalid_key(owner_browser, key):
    headers = {} if key is None else {"Idempotency-Key": key}
    refused(owner_browser.post(PATH, json=ENTRY, headers=headers), 422, "Idempotency-Key")
    assert entries(owner_browser) == []


def together(count: int, work) -> list:
    """Runs `work(number)` in `count` threads that all start at the same moment."""
    barrier = threading.Barrier(count)

    def run(number: int):
        barrier.wait()
        return work(number)

    with ThreadPoolExecutor(count) as pool:
        return list(pool.map(run, range(count)))


def same_person(browser, person, count: int) -> list:
    """Several browsers with one session, because one test client cannot send two requests at once."""
    copies = []
    for _ in range(count):
        copy = browser()
        copy.cookies = person.cookies
        copy.headers["X-CSRF-Token"] = person.headers["X-CSRF-Token"]
        copies.append(copy)
    return copies


def test_double_click_saves_once(browser, owner_browser):
    copies = same_person(browser, owner_browser, 6)
    answers = together(6, lambda number: post(copies[number], "double-click"))
    assert sorted(answer.status_code for answer in answers) == [200] * 5 + [201]
    assert len({answer.json()["id"] for answer in answers}) == 1
    assert len(entries(owner_browser)) == 1


# Update


def test_update_and_history(owner, owner_browser, join):
    entry = create(owner_browser, vat_amount="50.00")
    colleague = join("accountant")
    changed = put(colleague, entry, amount="1300.00", note="New price")
    assert changed.status_code == 200
    assert changed.json() == entry | {"amount": "1300.00", "note": "New price", "version": 2}
    assert entries(owner_browser) == [changed.json()]

    first, second = history(owner, entry)
    me = owner_browser.get("/v1/auth/me").json()["user"]["id"]
    assert first[:3] == (1, "created", me)
    assert second[:3] == (2, "updated", colleague.user_id)
    assert (first[3]["amount"], first[3]["vat_amount"], first[3]["note"]) == ("1250.50", "50.00", "")
    assert (second[3]["amount"], second[3]["vat_amount"], second[3]["note"]) == ("1300.00", "50.00", "New price")


@pytest.mark.parametrize("version", [1, 3])
def test_wrong_version(owner, owner_browser, version):
    entry = create(owner_browser)
    changed = put(owner_browser, entry, amount="2.00").json()
    refused(put(owner_browser, entry, amount="3.00", version=version), 409, "Someone else changed")
    assert entries(owner_browser) == [changed]
    assert len(history(owner, entry)) == 2


@pytest.mark.parametrize("version", [..., None, "1", 1.0, True, 0, -1, 2**31])
def test_version_is_required_and_a_whole_number(owner_browser, version):
    refused(put(owner_browser, create(owner_browser), version=version), 422, "Version")


def test_two_edits_at_once(owner, browser, owner_browser):
    entry = create(owner_browser)
    copies = same_person(browser, owner_browser, 5)
    answers = together(5, lambda number: put(copies[number], entry, amount=f"{number + 1}.00"))
    assert sorted(answer.status_code for answer in answers) == [200, 409, 409, 409, 409]
    winner = next(answer.json() for answer in answers if answer.status_code == 200)
    assert entries(owner_browser) == [winner]
    assert len(history(owner, entry)) == 2


@pytest.mark.parametrize("treatment", ["operating", "excluded_inventory"])
def test_treatment_stays_when_it_is_left_out(owner_browser, treatment):
    entry = create(owner_browser, treatment=treatment, description="Phone cases, 200 units")
    changed = put(owner_browser, entry, note="Arrived", treatment=...)
    assert changed.json()["treatment"] == treatment


def test_inventory_stays_inventory_on_edit(owner_browser):
    entry = create(owner_browser, treatment="excluded_inventory", description="Phone cases, 200 units")
    changed = put(owner_browser, entry, note="Arrived", amount="900.00").json()
    assert changed["treatment"] == "excluded_inventory"
    totals = owner_browser.get(PATH).json()["totals"]
    assert totals == ZERO_TOTALS | {"actual_excluded_inventory_total": "900.00"}


def test_treatment_changes_only_when_asked(owner, owner_browser):
    entry = create(owner_browser, treatment="excluded_inventory")
    assert put(owner_browser, entry, treatment="operating").json()["treatment"] == "operating"
    assert [row[3]["treatment"] for row in history(owner, entry)] == ["excluded_inventory", "operating"]


def test_vat_and_note_stay_when_left_out(owner_browser):
    entry = create(owner_browser, vat_amount="50.00", note="Keep me")
    kept = put(owner_browser, entry, note=...).json()
    assert (kept["vat_amount"], kept["note"]) == ("50.00", "Keep me")
    cleared = put(owner_browser, kept, vat_amount=None, note="").json()
    assert (cleared["vat_amount"], cleared["note"]) == (None, "")


def test_saved_vat_must_still_fit_the_new_amount(owner_browser):
    entry = create(owner_browser, vat_amount="50.00")
    refused(put(owner_browser, entry, amount="49.99"), 422, "must not be more than the amount")
    assert entries(owner_browser) == [entry]


@pytest.mark.parametrize("changes", [{"amount": "10.005"}, {"amount": "0"}, {"description": ""}, {"id": "x"}], ids=str)
def test_invalid_update(owner_browser, changes):
    entry = create(owner_browser)
    refused(put(owner_browser, entry, **changes), 422)
    assert entries(owner_browser) == [entry]


def test_reversed_entry_and_its_reversal_cannot_be_edited(owner_browser):
    entry = create(owner_browser)
    reversal = reversed_by(owner_browser, entry)
    refused(put(owner_browser, entry), 409, "has been reversed")
    refused(put(owner_browser, reversal, amount="5.00"), 409, "reverses another one")


def test_edit_that_waits_for_a_reversal(owner, owner_browser):
    """The reversal is saved while the edit waits for the lock, so the edit must notice it."""
    entry = create(owner_browser)
    with someone_else_first(owner, entry) as (other, start):
        waiting = start(put, owner_browser, entry)
        other.execute(REVERSE_SQL, [entry["id"]])
        other.commit()
        refused(waiting.result(10), 409, "has been reversed")


# Delete and restore


def test_delete_and_restore_keep_the_entry_and_its_history(owner, owner_browser, join):
    entry = create(owner_browser, vat_amount="50.00", note="Keep me", date=day(-40))
    colleague = join("accountant")
    deleted(colleague, entry)
    assert owner_browser.get(PATH).json() == {"currency": "AED", "expenses": [], "totals": ZERO_TOTALS}
    row = owner.execute(
        "select deleted_at is not null, deleted_by::text from app.expenses where id = %s", [entry["id"]]
    ).fetchone()
    assert row == (True, colleague.user_id)

    restored = restore(owner_browser, entry)
    assert restored.status_code == 200
    assert restored.json() == entry | {"version": 3}
    assert entries(owner_browser) == [restored.json()]
    row = owner.execute("select deleted_at, deleted_by from app.expenses where id = %s", [entry["id"]]).fetchone()
    assert row == (None, None)

    me = owner_browser.get("/v1/auth/me").json()["user"]["id"]
    revisions = history(owner, entry)
    assert [revision[:3] for revision in revisions] == [
        (1, "created", me),
        (2, "deleted", colleague.user_id),
        (3, "restored", me),
    ]
    assert {revision[3]["amount"] for revision in revisions} == {"1250.50"}
    assert [revision[3]["deleted_at"] is not None for revision in revisions] == [False, True, False]


def test_repeated_delete_and_restore_change_nothing(owner, owner_browser):
    """The reply to the first request may have been lost."""
    entry = create(owner_browser)
    assert restore(owner_browser, entry).json() == entry
    deleted(owner_browser, entry)
    deleted(owner_browser, entry)
    assert len(history(owner, entry)) == 2
    first = restore(owner_browser, entry)
    assert restore(owner_browser, entry).json() == first.json()
    assert len(history(owner, entry)) == 3


def test_deleted_entry_cannot_be_edited_or_reversed(owner_browser):
    entry = create(owner_browser)
    deleted(owner_browser, entry)
    unknown = entry | {"id": str(uuid.uuid4())}
    for request in (put, reverse):
        answers = [request(owner_browser, entry), request(owner_browser, unknown)]
        for answer in answers:
            refused(answer, 404)
        assert answers[0].json() == answers[1].json()


def test_unknown_entry(owner_browser):
    for request in (delete, restore, reverse):
        refused(request(owner_browser, {"id": str(uuid.uuid4())}), 404, "not found")
        refused(request(owner_browser, {"id": "not-an-id"}), 422, "not a valid id")


def test_reversed_entry_cannot_be_deleted_before_its_reversal(owner_browser):
    entry = create(owner_browser)
    reversal = reversed_by(owner_browser, entry)
    refused(delete(owner_browser, entry), 409, "Delete the reversal first")
    deleted(owner_browser, reversal)
    deleted(owner_browser, entry)
    assert entries(owner_browser) == []


def test_restore_needs_the_original(owner_browser):
    entry = create(owner_browser)
    reversal = reversed_by(owner_browser, entry)
    deleted(owner_browser, reversal)
    deleted(owner_browser, entry)
    refused(restore(owner_browser, reversal), 409, "Restore that entry first")
    assert restore(owner_browser, entry).status_code == 200
    assert restore(owner_browser, reversal).status_code == 200
    assert totals(owner_browser) == ZERO_TOTALS


def test_restore_is_refused_while_another_reversal_is_live(owner_browser):
    entry = create(owner_browser)
    first = reversed_by(owner_browser, entry)
    deleted(owner_browser, first)
    second = reversed_by(owner_browser, entry)
    refused(restore(owner_browser, first), 409, "another reversal")
    deleted(owner_browser, second)
    assert restore(owner_browser, first).status_code == 200


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": "1250.51"},
        {"vat_amount": "1.00"},
        {"vat_amount": None},
        {"category": "Other"},
        {"treatment": "excluded_inventory"},
        {"date": day(1)},
    ],
    ids=str,
)
def test_restore_is_refused_when_the_reversal_no_longer_fits(owner_browser, changes):
    entry = create(owner_browser, vat_amount="50.00")
    reversal = reversed_by(owner_browser, entry)
    deleted(owner_browser, reversal)
    assert put(owner_browser, entry, **changes).status_code == 200
    refused(restore(owner_browser, reversal), 409, "no longer fits")
    assert len(entries(owner_browser)) == 1


def test_restored_reversal_never_stays_upcoming_alone(owner_browser):
    entry = create(owner_browser, date=day(5))
    reversal = reversed_by(owner_browser, entry)
    deleted(owner_browser, reversal)
    put(owner_browser, entry, date=day(0))
    refused(restore(owner_browser, reversal), 409, "no longer fits")
    assert totals(owner_browser) == ZERO_TOTALS | {"actual_operating_total": "1250.50"}


# Reverse


@pytest.mark.parametrize("treatment", ["operating", "excluded_inventory"])
@pytest.mark.parametrize(("vat", "negated"), [("50.00", "-50.00"), ("0.00", "0.00"), (None, None)])
def test_reverse(owner, owner_browser, treatment, vat, negated):
    entry = create(owner_browser, vat_amount=vat, treatment=treatment, category="Packaging", note="Mine", date=day(-3))
    reversal = reversed_by(owner_browser, entry)
    assert reversal == entry | {
        "id": reversal["id"],
        "amount": "-1250.50",
        "vat_amount": negated,
        "date": day(0),
        "note": "",
        "reversal_of": entry["id"],
        "created_at": reversal["created_at"],
    }
    assert entries(owner_browser) == [reversal, entry]
    assert totals(owner_browser) == ZERO_TOTALS
    [(version, action, _, snapshot)] = history(owner, reversal)
    assert (version, action, snapshot["amount"]) == (1, "reversal_created", "-1250.50")
    assert snapshot["reversal_of"] == entry["id"]


def test_reverse_twice_and_reverse_a_reversal(owner_browser):
    entry = create(owner_browser)
    reversal = reversed_by(owner_browser, entry)
    refused(reverse(owner_browser, entry), 409, "already been reversed")
    refused(reverse(owner_browser, reversal), 409, "cannot be reversed")
    assert len(entries(owner_browser)) == 2


@pytest.mark.parametrize(("offset", "status"), [(-11, 422), (-10, 201), (-1, 201), (0, 201), (1, 422)])
def test_date_of_a_reversal(owner_browser, offset, status):
    entry = create(owner_browser, date=day(-10))
    response = reverse(owner_browser, entry, date=day(offset))
    assert response.status_code == status, response.text
    if status == 201:
        assert response.json()["date"] == day(offset)
    else:
        refused(response, 422, "up to today")
        assert entries(owner_browser) == [entry]


@pytest.mark.parametrize("body", [{"date": 20000}, {"date": "tomorrow"}, {"amount": "-1.00"}])
def test_invalid_reversal(owner_browser, body):
    entry = create(owner_browser)
    refused(reverse(owner_browser, entry, **body), 422)
    assert entries(owner_browser) == [entry]


@pytest.mark.parametrize("body", [{}, {"date": day(0)}, {"date": day(30)}], ids=["no date", "today", "own date"])
@pytest.mark.parametrize("treatment", ["operating", "excluded_inventory"])
def test_reversal_of_a_scheduled_entry_never_touches_the_actuals(owner_browser, body, treatment):
    create(owner_browser, amount="10.00", treatment=treatment)
    before = totals(owner_browser)
    entry = create(owner_browser, date=day(30), treatment=treatment)
    reversal = reversed_by(owner_browser, entry, **body)
    assert (reversal["date"], reversal["is_scheduled"]) == (day(30), True)
    assert totals(owner_browser) == before


def test_retried_reversal_returns_the_same_entry(owner, owner_browser):
    entry = create(owner_browser)
    first = reverse(owner_browser, entry, "reverse-key-1", date=day(0))
    again = reverse(owner_browser, entry, "reverse-key-1", date=day(0))
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json() == first.json()
    assert len(entries(owner_browser)) == 2
    assert len(history(owner, first.json())) == 1


def test_reversal_key_belongs_to_one_request(owner_browser):
    entry, other = create(owner_browser, date=day(-5)), create(owner_browser)
    post(owner_browser, "create-key-1")
    reverse(owner_browser, entry, "reverse-key-1", date=day(0))
    count = len(entries(owner_browser))
    refused(reverse(owner_browser, entry, "reverse-key-1", date=day(-1)), 409, "different details")
    refused(reverse(owner_browser, other, "reverse-key-1", date=day(0)), 409, "different details")
    refused(reverse(owner_browser, other, "create-key-1"), 409, "different details")
    refused(post(owner_browser, "reverse-key-1"), 409, "different details")
    assert len(entries(owner_browser)) == count


def test_late_retry_does_not_reverse_again(owner_browser):
    entry = create(owner_browser)
    deleted(owner_browser, reverse(owner_browser, entry, "reverse-key-1").json())
    refused(reverse(owner_browser, entry, "reverse-key-1"), 409, "since been deleted")
    assert entries(owner_browser) == [entry]


def test_reversal_needs_a_key(owner_browser):
    entry = create(owner_browser)
    refused(owner_browser.post(f"{PATH}/{entry['id']}/reverse", json={"date": day(0)}), 422, "Idempotency-Key")
    assert entries(owner_browser) == [entry]


# Several people at once


def test_two_reversals_at_once(browser, owner_browser):
    entry = create(owner_browser)
    copies = same_person(browser, owner_browser, 5)
    answers = together(5, lambda number: reverse(copies[number], entry))
    assert sorted(answer.status_code for answer in answers) == [201] + [409] * 4
    assert totals(owner_browser) == ZERO_TOTALS


def test_double_click_reverses_once(browser, owner_browser):
    entry = create(owner_browser)
    copies = same_person(browser, owner_browser, 5)
    answers = together(5, lambda number: reverse(copies[number], entry, "double-click"))
    assert sorted(answer.status_code for answer in answers) == [200] * 4 + [201]
    assert len({answer.json()["id"] for answer in answers}) == 1
    assert len(entries(owner_browser)) == 2


def test_one_key_for_two_entries_at_once(browser, owner_browser):
    items = [create(owner_browser) for _ in range(4)]
    copies = same_person(browser, owner_browser, 4)
    answers = together(4, lambda number: reverse(copies[number], items[number], "shared-key"))
    assert sorted(answer.status_code for answer in answers) == [201] + [409] * 3
    assert len(entries(owner_browser)) == 5


def test_delete_that_waits_for_a_reversal(owner, owner_browser):
    entry = create(owner_browser)
    with someone_else_first(owner, entry) as (other, start):
        waiting = start(delete, owner_browser, entry)
        other.execute(REVERSE_SQL, [entry["id"]])
        other.commit()
        refused(waiting.result(10), 409, "has been reversed")
    assert len(entries(owner_browser)) == 2


def test_reversal_that_waits_for_a_delete(owner, owner_browser):
    entry = create(owner_browser)
    with someone_else_first(owner, entry) as (other, start):
        waiting = start(reverse, owner_browser, entry)
        other.execute(DELETE_SQL, [entry["id"]])
        other.commit()
        refused(waiting.result(10), 404)
    assert entries(owner_browser) == []


def test_restored_reversal_that_waits_for_a_new_one(owner, owner_browser):
    entry = create(owner_browser)
    first = reversed_by(owner_browser, entry)
    deleted(owner_browser, first)
    with someone_else_first(owner, entry) as (other, start):
        waiting = start(restore, owner_browser, first)
        other.execute(REVERSE_SQL, [entry["id"]])
        other.commit()
        refused(waiting.result(10), 409, "another reversal")
    assert totals(owner_browser) == ZERO_TOTALS


def test_everything_at_once_never_leaves_a_reversal_alone(browser, owner_browser):
    """Reverse, delete and restore race for the same pair. None may fail with a 500 or a deadlock."""
    copies = same_person(browser, owner_browser, 6)
    for _ in range(8):
        entry = create(owner_browser)
        reversal = reversed_by(owner_browser, entry)
        deleted(owner_browser, reversal)
        work = [
            lambda: reverse(copies[0], entry),  # noqa: B023
            lambda: restore(copies[1], reversal),  # noqa: B023
            lambda: delete(copies[2], entry),  # noqa: B023
            lambda: restore(copies[3], entry),  # noqa: B023
            lambda: delete(copies[4], reversal),  # noqa: B023
            lambda: put(copies[5], entry, amount="9.00"),  # noqa: B023
        ]
        answers = together(6, lambda number: work[number]())  # noqa: B023
        assert {answer.status_code for answer in answers} <= {200, 201, 204, 404, 409}
        live = {item["id"]: item for item in entries(owner_browser)}
        reversals = [item for item in live.values() if item["reversal_of"] == entry["id"]]
        assert len(reversals) <= 1
        for item in reversals:
            assert live[entry["id"]]["amount"] == item["amount"].removeprefix("-")


# Midnight in the UAE


@pytest.fixture
def at(owner):
    """Sets the clock of the UAE date rule. The rest of the function stays as the migration wrote it."""
    [(real,)] = owner.execute("select pg_get_functiondef('app.uae_today()'::regprocedure)").fetchall()
    assert real.count("now()") == 1

    def set_clock(utc: str) -> None:
        owner.execute(real.replace("now()", f"'{utc}+00'::timestamptz"))

    yield set_clock
    owner.execute(real)


def test_uae_midnight_moves_an_entry_and_its_reversal_together(at, owner_browser):
    """Midnight in the UAE is 20:00 UTC the day before."""
    at("2026-12-31 19:59:59")
    kept = create(owner_browser, amount="100.00", date="2027-01-01")
    cancelled = create(owner_browser, amount="8500.00", date="2027-01-01")
    stock = create(owner_browser, amount="30.00", date="2027-01-01", treatment="excluded_inventory")
    reversal = reversed_by(owner_browser, cancelled, date="2026-12-31")
    assert reversal["date"] == "2027-01-01"
    assert all(entry["is_scheduled"] for entry in entries(owner_browser))
    assert totals(owner_browser) == ZERO_TOTALS | {
        "upcoming_operating_total": "100.00",
        "upcoming_excluded_inventory_total": "30.00",
    }

    at("2026-12-31 20:00:00")
    listed = entries(owner_browser)
    assert {entry["id"] for entry in listed} == {kept["id"], cancelled["id"], stock["id"], reversal["id"]}
    assert not any(entry["is_scheduled"] for entry in listed)
    assert totals(owner_browser) == ZERO_TOTALS | {
        "actual_operating_total": "100.00",
        "actual_excluded_inventory_total": "30.00",
    }


def test_reversal_after_uae_midnight_is_dated_by_the_uae(at, owner_browser):
    """In UTC it is still the day before."""
    at("2026-12-31 20:00:00")
    entry = create(owner_browser, date="2026-12-15")
    assert reversed_by(owner_browser, entry)["date"] == "2027-01-01"


def test_retry_after_midnight_returns_the_first_reversal(at, owner_browser):
    at("2026-12-31 19:59:59")
    entry = create(owner_browser, date="2026-12-15")
    first = reverse(owner_browser, entry, "reverse-key-1")
    at("2026-12-31 20:00:00")
    again = reverse(owner_browser, entry, "reverse-key-1")
    assert (again.status_code, again.json()) == (200, first.json())
    assert first.json()["date"] == "2026-12-31"


# Who may do what


def test_another_organization_sees_and_changes_nothing(owner, browser, owner_browser, new_organization):
    entry = create(owner_browser)
    stranger = browser()
    new_organization("Stranger", "stranger@example.com")
    stranger.sign_in("stranger@example.com")
    assert stranger.get(PATH).json() == {"currency": "AED", "expenses": [], "totals": ZERO_TOTALS}
    refused(put(stranger, entry, amount="1.00"), 404)
    for request in (delete, restore, reverse):
        refused(request(stranger, entry), 404)
    assert entries(owner_browser) == [entry]
    assert len(history(owner, entry)) == 1

    deleted(owner_browser, entry)
    refused(delete(stranger, entry), 404)
    refused(restore(stranger, entry), 404)
    assert entries(owner_browser) == []


def test_viewer_reads_only(owner_browser, join):
    entry = create(owner_browser)
    viewer = join("viewer")
    assert viewer.get(PATH).json() == owner_browser.get(PATH).json()
    refused(post(viewer), 403, "not change it")
    refused(put(viewer, entry, amount="1.00"), 403, "not change it")
    for request in (delete, restore, reverse):
        refused(request(viewer, entry), 403, "not change it")
    assert entries(owner_browser) == [entry]


def test_accountant_writes(join):
    accountant = join("accountant")
    entry = create(accountant)
    assert put(accountant, entry, amount="1.00").status_code == 200
    deleted(accountant, reversed_by(accountant, entry))
    deleted(accountant, entry)
    assert restore(accountant, entry).status_code == 200


def test_removed_member_is_refused(owner_browser, join):
    person = join("accountant")
    entry = create(person)
    owner_browser.delete(f"/v1/members/{person.user_id}")
    refused(person.get(PATH), 401)
    refused(post(person), 401)
    for request in (put, delete, restore, reverse):
        refused(request(person, entry), 401)


def test_change_needs_the_csrf_token(owner_browser):
    entry = create(owner_browser)
    del owner_browser.headers["X-CSRF-Token"]
    refused(post(owner_browser), 403, "Reload")
    for request in (put, delete, restore, reverse):
        refused(request(owner_browser, entry), 403, "Reload")
    assert entries(owner_browser) == [entry]
