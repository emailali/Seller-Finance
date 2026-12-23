"""Expense rules: values, versions, soft delete, history, reversals and scheduled dates."""

from datetime import timedelta
from decimal import Decimal

import pytest
from psycopg import errors
from support import add_member, change_expense, new_expense, race, set_context, uae_today

TOMORROW = timedelta(days=1)


@pytest.fixture
def saved(connect, org_a):
    """Commits a new expense of organization A and returns its id."""

    def save(**changes):
        with connect() as connection:
            set_context(connection, org_a.user, org_a.org)
            return new_expense(connection, org_a, **changes)

    return save


# Values


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": "0"},
        {"amount": "-1"},
        {"amount": "NaN"},
        {"vat_amount": "NaN"},
        {"vat_amount": "100.01"},
        {"vat_amount": "-5"},
        {"category": "Food"},
        {"treatment": "maybe"},
        {"currency": "USD"},
        {"description": "   "},
        {"description": "x" * 201},
        {"note": "x" * 501},
        {"idempotency_key": "short"},
        {"request_hash": "not-a-hash"},
    ],
    ids=str,
)
def test_invalid_value_is_refused(as_a, org_a, changes):
    with pytest.raises(errors.CheckViolation):
        new_expense(as_a, org_a, **changes)


def test_treatment_is_never_guessed(as_a, org_a):
    with pytest.raises(errors.NotNullViolation, match="treatment"):
        new_expense(as_a, org_a, treatment=None)


def test_amount_limit(as_a, org_a):
    largest = new_expense(as_a, org_a, amount="999999999999.99")
    amount = as_a.execute("select amount from app.expenses where id = %s", [largest]).fetchone()[0]
    assert amount == Decimal("999999999999.99")
    with pytest.raises(errors.NumericValueOutOfRange):
        new_expense(as_a, org_a, amount="1000000000000.00")


def test_vat_is_never_inferred(as_a, org_a):
    expense = new_expense(as_a, org_a, amount="105.00")
    assert as_a.execute("select vat_amount from app.expenses where id = %s", [expense]).fetchone() == (None,)


# Idempotency and the actor


def test_same_key_is_refused_in_one_organization(as_a, org_a):
    with pytest.raises(errors.UniqueViolation):
        new_expense(as_a, org_a, idempotency_key="shared-key-1")


def test_same_key_is_allowed_in_two_organizations(owner, org_a, org_b):
    used = owner.execute(
        "select count(*) from app.expenses where idempotency_key = 'shared-key-1' and organization_id = any(%s)",
        [[org_a.org, org_b.org]],
    ).fetchone()[0]
    assert used == 2


def test_key_of_a_deleted_expense_stays_used(as_a, org_a):
    expense = new_expense(as_a, org_a, idempotency_key="deleted-key")
    change_expense(as_a, expense, "deleted_at = now()")
    with pytest.raises(errors.UniqueViolation):
        new_expense(as_a, org_a, idempotency_key="deleted-key")


def test_actor_comes_from_the_context_and_not_from_the_input(owner, as_a, org_a):
    colleague = add_member(owner, org_a.org, role="accountant")
    expense = new_expense(as_a, org_a, created_by=colleague, updated_by=colleague)
    actors = as_a.execute("select created_by, updated_by from app.expenses where id = %s", [expense]).fetchone()
    assert actors == (org_a.user, org_a.user)


# Optimistic version


def test_stale_version_changes_nothing(as_a, org_a):
    expense = new_expense(as_a, org_a)
    edit = "update app.expenses set version = version + 1, note = %s where id = %s and version = 1"
    assert as_a.execute(edit, ["first", expense]).rowcount == 1
    assert as_a.execute(edit, ["second", expense]).rowcount == 0


@pytest.mark.parametrize("version", ["version", "version + 2", "1"])
def test_version_must_rise_by_one(as_a, org_a, version):
    expense = new_expense(as_a, org_a)
    with pytest.raises(errors.CheckViolation, match="Expected version 2"):
        as_a.execute(f"update app.expenses set version = {version}, note = 'x' where id = %s", [expense])


# Soft delete and history


def test_every_change_is_in_the_history(as_a, org_a):
    expense = new_expense(as_a, org_a, vat_amount="4.76")
    change_expense(as_a, expense, "note = 'edited'")
    change_expense(as_a, expense, "deleted_at = now()")
    change_expense(as_a, expense, "deleted_at = null")
    history = as_a.execute(
        """select version, action, actor_id, snapshot ->> 'amount', snapshot ->> 'vat_amount',
                  jsonb_typeof(snapshot -> 'amount')
           from app.expense_revisions where expense_id = %s order by version""",
        [expense],
    ).fetchall()
    assert [row[:2] for row in history] == [(1, "created"), (2, "updated"), (3, "deleted"), (4, "restored")]
    assert {row[2:] for row in history} == {(org_a.user, "100.00", "4.76", "string")}


def test_deleted_expense_leaves_the_live_view(as_a, org_a):
    expense = new_expense(as_a, org_a)
    live = "select count(*) from app.live_expenses where id = %s"
    assert as_a.execute(live, [expense]).fetchone()[0] == 1
    change_expense(as_a, expense, "deleted_at = now()")
    assert as_a.execute(live, [expense]).fetchone()[0] == 0


@pytest.mark.parametrize("change", ["note = 'x'", "deleted_at = null, note = 'x'", "deleted_at = now()"])
def test_deleted_expense_cannot_be_edited_or_deleted_again(as_a, org_a, change):
    expense = new_expense(as_a, org_a)
    change_expense(as_a, expense, "deleted_at = now()")
    with pytest.raises(errors.CheckViolation):
        change_expense(as_a, expense, change)


# Reversals


@pytest.fixture
def reversed_pair(as_a, org_a):
    original = new_expense(as_a, org_a, vat_amount="5.00")
    reversal = new_expense(as_a, org_a, amount="-100.00", vat_amount="-5.00", reversal_of=original)
    return original, reversal


@pytest.mark.parametrize("change", ["note = 'x'", "deleted_at = now()"])
def test_reversed_expense_is_locked(as_a, reversed_pair, change):
    with pytest.raises(errors.CheckViolation, match="live reversal"):
        change_expense(as_a, reversed_pair[0], change)


def test_reversal_cannot_be_edited(as_a, reversed_pair):
    with pytest.raises(errors.CheckViolation, match="reversal cannot be edited"):
        change_expense(as_a, reversed_pair[1], "note = 'x'")


def test_reversal_cannot_be_reversed(as_a, org_a, reversed_pair):
    # The sign check would refuse a positive reversal first, so the original's sign is used here.
    with pytest.raises(errors.CheckViolation, match="cannot be reversed"):
        new_expense(as_a, org_a, amount="-100.00", reversal_of=reversed_pair[1])


def test_only_one_live_reversal(as_a, org_a, reversed_pair):
    with pytest.raises(errors.UniqueViolation):
        new_expense(as_a, org_a, amount="-100.00", vat_amount="-5.00", reversal_of=reversed_pair[0])


def test_deleting_the_reversal_unlocks_the_original(as_a, reversed_pair):
    original, reversal = reversed_pair
    change_expense(as_a, reversal, "deleted_at = now()")
    assert change_expense(as_a, original, "note = 'x'") == 1


def test_reversal_of_a_deleted_expense_cannot_be_restored(as_a, reversed_pair):
    original, reversal = reversed_pair
    change_expense(as_a, reversal, "deleted_at = now()")
    change_expense(as_a, original, "deleted_at = now()")
    with pytest.raises(errors.ForeignKeyViolation):
        change_expense(as_a, reversal, "deleted_at = null")


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": "-99.00"},
        {"vat_amount": None},
        {"category": "Other"},
        {"treatment": "excluded_inventory"},
    ],
    ids=str,
)
def test_reversal_must_match_the_original(as_a, org_a, changes):
    original = new_expense(as_a, org_a, vat_amount="5.00")
    values = {"amount": "-100.00", "vat_amount": "-5.00", "reversal_of": original}
    with pytest.raises(errors.CheckViolation, match="must negate"):
        new_expense(as_a, org_a, **{**values, **changes})


def test_expense_of_another_organization_cannot_be_reversed(as_a, org_a, org_b):
    with pytest.raises(errors.ForeignKeyViolation):
        new_expense(as_a, org_a, amount="-500.00", reversal_of=org_b.rows["expenses"])


# Scheduled dates


def test_expense_is_scheduled_until_its_date_in_the_uae(as_a, org_a):
    today = new_expense(as_a, org_a)
    tomorrow = new_expense(as_a, org_a, expense_date=uae_today() + TOMORROW)
    found = as_a.execute(
        "select id, is_scheduled from app.live_expenses where id = any(%s)", [[today, tomorrow]]
    ).fetchall()
    assert dict(found) == {today: False, tomorrow: True}


def test_reversal_of_a_scheduled_expense_takes_its_date(as_a, org_a):
    date = uae_today() + timedelta(days=60)
    original = new_expense(as_a, org_a, expense_date=date)
    reversal = {"amount": "-100.00", "reversal_of": original}
    with pytest.raises(errors.CheckViolation, match="takes its date"), as_a.transaction():
        new_expense(as_a, org_a, **reversal, expense_date=uae_today())
    assert new_expense(as_a, org_a, **reversal, expense_date=date)


# Races: the second transaction starts while the first one still holds its locks


def reverse(expense, tenant):
    return lambda connection: new_expense(connection, tenant, amount="-100.00", reversal_of=expense)


def change(expense, assignments):
    return lambda connection: change_expense(connection, expense, assignments)


def test_race_two_reversals(connect, owner, org_a, saved):
    expense = saved()
    blocked, result = race(connect, owner, org_a, reverse(expense, org_a), reverse(expense, org_a))
    assert blocked
    assert isinstance(result, errors.UniqueViolation)


def test_race_reversal_then_delete(connect, owner, org_a, saved):
    expense = saved()
    blocked, result = race(connect, owner, org_a, reverse(expense, org_a), change(expense, "deleted_at = now()"))
    assert blocked
    assert isinstance(result, errors.CheckViolation)


def test_race_delete_then_reversal(connect, owner, org_a, saved):
    expense = saved()
    blocked, result = race(connect, owner, org_a, change(expense, "deleted_at = now()"), reverse(expense, org_a))
    assert blocked
    assert isinstance(result, errors.ForeignKeyViolation)


def test_race_two_edits_of_the_same_version(connect, owner, org_a, saved):
    expense = saved()

    def edit(connection):
        return connection.execute(
            "update app.expenses set version = version + 1, note = 'x' where id = %s and version = 1", [expense]
        ).rowcount

    blocked, updated_rows = race(connect, owner, org_a, edit, edit)
    assert blocked
    assert updated_rows == 0


def test_race_two_saves_with_one_key(connect, owner, org_a):
    def save(connection):
        return new_expense(connection, org_a, idempotency_key=f"race-{org_a.org}")

    blocked, result = race(connect, owner, org_a, save, save)
    assert blocked
    assert isinstance(result, errors.UniqueViolation)
