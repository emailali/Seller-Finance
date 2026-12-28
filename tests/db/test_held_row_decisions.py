"""The database refuses a wrong decision about a held row, whatever the backend does."""

import pytest
from psycopg import errors
from support import insert, set_context


@pytest.fixture
def held(as_a, org_a):
    """Adds a held row to the live statement of the first organization."""
    numbers = iter(range(1000, 2000))

    def add(reason="unknown_line_type", amount="7", **changes):
        values = {
            "organization_id": org_a.org,
            "upload_file_id": org_a.rows["upload_files"],
            "statement_id": org_a.rows["statements"],
            "row_number": next(numbers),
            "reason": reason,
            "amount": amount,
        }
        return insert(as_a, "quarantined_lines", **{**values, **changes})

    return add


def decide(connection, tenant, row, **changes):
    values = {
        "organization_id": tenant.org,
        "quarantined_line_id": row,
        "kind": "classification",
        "classification": "other_fees",
        "amount": "7",
        "decided_by": tenant.user,
    }
    return insert(connection, "held_row_decisions", **{**values, **changes})


def resolution(connection, row):
    return connection.execute("select resolution from app.quarantined_lines where id = %s", [row]).fetchone()[0]


def test_a_decision_resolves_the_row_and_taking_it_back_opens_it(as_a, org_a, held):
    row = held()
    decision = decide(as_a, org_a, row)
    assert resolution(as_a, row) == "member"
    void = "update app.held_row_decisions set voided_at = now(), voided_by = decided_by where id = %s"
    as_a.execute(void, [decision])
    assert resolution(as_a, row) is None
    with pytest.raises(errors.CheckViolation, match="taken back, once"), as_a.transaction():
        as_a.execute(void, [decision])
    assert decide(as_a, org_a, row, classification="sale"), "it can be decided again"
    with pytest.raises(errors.UniqueViolation), as_a.transaction():
        decide(as_a, org_a, row)
    as_a.execute("set constraints all immediate")


@pytest.mark.parametrize(
    ("row", "decision", "message"),
    [
        ({"amount": None, "reason": "unreadable_amount"}, {"amount": "7"}, "needs an amount from a member"),
        ({"reason": "unsupported_currency"}, {}, "needs an amount from a member"),
        ({}, {"amount": "8"}, "keeps the amount"),
        ({}, {"classification": "left_out", "amount": "8"}, "keeps the amount that was read"),
        ({"reason": "other_marketplace"}, {}, "another marketplace"),
        ({"statement_id": None}, {}, "belongs to no statement"),
        ({"amount": None}, {"kind": "adjustment", "amount": "0"}, "adjustment_counts"),
        ({"amount": None}, {"kind": "adjustment", "classification": "left_out"}, "adjustment_counts"),
        ({}, {"classification": "profit"}, "classification_check"),
    ],
    ids=str,
)
def test_a_wrong_decision_is_refused(as_a, org_a, held, row, decision, message):
    with pytest.raises(errors.CheckViolation, match=message):
        decide(as_a, org_a, held(**row), **decision)


def test_a_typed_amount_is_an_adjustment(as_a, org_a, held):
    row = held("unreadable_amount", None)
    assert decide(as_a, org_a, row, kind="adjustment", amount="-12.5")
    assert resolution(as_a, row) == "member"
    assert as_a.execute("select amount from app.quarantined_lines where id = %s", [row]).fetchone() == (None,)
    edited = held()
    assert decide(as_a, org_a, edited, kind="adjustment", amount="9")
    kept = as_a.execute("select amount::text from app.quarantined_lines where id = %s", [edited]).fetchone()
    assert kept == ("7.0000",), "the amount of the report stays as it was"


@pytest.mark.parametrize(
    ("reason", "amount", "changes"),
    [("duplicate_row", "7", {}), ("unreadable_amount", None, {}), ("unreadable_date", "7", {"statement_id": None})],
)
def test_every_held_row_can_be_skipped(as_a, org_a, held, reason, amount, changes):
    row = held(reason, amount, **changes)
    assert decide(as_a, org_a, row, classification="left_out", amount=amount or "0")


def test_a_row_cannot_be_called_resolved_without_a_decision(as_a, org_a, held):
    row = held()
    as_a.execute("set constraints all immediate")
    with pytest.raises(errors.CheckViolation, match="only by one"), as_a.transaction():
        as_a.execute(
            "update app.quarantined_lines set resolution = 'member', resolved_by = %s, resolved_at = now() where id = %s",
            [org_a.user, row],
        )
    decide(as_a, org_a, row)
    with pytest.raises(errors.CheckViolation, match="only by one"), as_a.transaction():
        as_a.execute(
            "update app.quarantined_lines set resolution = null, resolved_by = null, resolved_at = null where id = %s",
            [row],
        )


def test_a_replaced_statement_takes_no_new_decision(as_a, org_a, held):
    statement = insert(
        as_a, "statements", organization_id=org_a.org, marketplace_account_id=org_a.rows["marketplace_accounts"],
        upload_batch_id=org_a.rows["upload_batches"], statement_ref="ST-OLD", period_start="2026-10-01",
        period_end="2026-10-31", currency="AED",
    )  # fmt: skip
    row = held(statement_id=statement)
    decision = decide(as_a, org_a, row)
    other = held(statement_id=statement)
    as_a.execute("update app.statements set superseded_at = now() where id = %s", [statement])
    with pytest.raises(errors.CheckViolation, match="was replaced"), as_a.transaction():
        decide(as_a, org_a, other)
    with pytest.raises(errors.CheckViolation, match="was replaced"), as_a.transaction():
        as_a.execute(
            "update app.held_row_decisions set voided_at = now(), voided_by = decided_by where id = %s", [decision]
        )
    assert resolution(as_a, row) == "member", "the earlier state stays as it was"
    assert decide(as_a, org_a, held(), carried_from=decision)


@pytest.mark.parametrize("column", ["amount = 9", "classification = 'sale'", "decided_by = gen_random_uuid()"])
def test_a_decision_cannot_be_rewritten(as_a, column):
    with pytest.raises(errors.InsufficientPrivilege):
        as_a.execute(f"update app.held_row_decisions set {column}")


def test_the_row_of_another_organization_cannot_be_decided(backend, org_a, org_b):
    set_context(backend, org_a.user, org_a.org)
    with pytest.raises((errors.CheckViolation, errors.ForeignKeyViolation)):
        decide(backend, org_a, org_b.rows["quarantined_lines"])


def test_no_column_takes_free_text(owner):
    columns = owner.execute(
        "select column_name from information_schema.columns where table_schema = 'app' and table_name = 'held_row_decisions'"
    ).fetchall()
    assert {row[0] for row in columns} == {
        "id", "organization_id", "quarantined_line_id", "kind", "classification", "amount", "decided_by", "decided_at",
        "carried_from", "created_at", "voided_at", "voided_by",
    }  # fmt: skip
