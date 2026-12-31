"""Upload batches, file limits, column mappings, quarantine, statement lines and calculation results."""

import uuid
from itertools import pairwise

import pytest
from psycopg import errors
from psycopg.types.json import Jsonb
from support import HASH, OTHER_HASH, insert

STEPS = [
    "uploaded",
    "inspected",
    "identified",
    "mapped",
    "validated",
    "previewed",
    "confirmed",
    "processing",
    "processed",
]


# Batch states


def move(connection, batch, state: str, **changes) -> None:
    values = {"state": state, **changes}
    assignments = ", ".join(f"{column} = %s" for column in values)
    connection.execute(f"update app.upload_batches set {assignments} where id = %s", [*values.values(), batch])


def step_values(tenant, state: str) -> dict:
    if state == "previewed":
        return {"preview_fingerprint": HASH}
    if state == "confirmed":
        return {
            "confirmed_at": "2026-12-01T10:00:00Z",
            "confirmed_by": tenant.user,
            "confirm_idempotency_key": uuid.uuid4().hex,
            "confirm_request_hash": HASH,
        }
    return {}


def batch_at(connection, tenant, state: str):
    batch = insert(
        connection,
        "upload_batches",
        organization_id=tenant.org,
        created_by=tenant.user,
        marketplace_account_id=tenant.rows["marketplace_accounts"],
    )
    for step in STEPS[1 : STEPS.index(state) + 1]:
        move(connection, batch, step, **step_values(tenant, step))
    return batch


ALLOWED = {(a, b) for a, b in pairwise(STEPS)}
ALLOWED |= {(state, "failed") for state in STEPS[:-1]}
ALLOWED |= {(state, end) for state in STEPS[: STEPS.index("confirmed")] for end in ("cancelled", "expired")}
ALLOWED.add(("processed", "reset"))
ALL_MOVES = [(a, b) for a in STEPS for b in [*STEPS, "failed", "cancelled", "expired", "reset"] if a != b]


@pytest.mark.parametrize(("start", "end"), ALL_MOVES)
def test_batch_moves(as_a, org_a, start, end):
    """Every pair. Values that the target state needs are set, so only the state rule can refuse."""
    batch = batch_at(as_a, org_a, start)
    values = {} if STEPS.index(start) >= STEPS.index("previewed") else step_values(org_a, end)
    if (start, end) in ALLOWED:
        move(as_a, batch, end, **(step_values(org_a, end)))
    else:
        with pytest.raises(errors.CheckViolation):
            move(as_a, batch, end, **values)


@pytest.mark.parametrize("end", ["failed", "cancelled", "expired"])
def test_ended_batch_is_final(as_a, org_a, end):
    batch = batch_at(as_a, org_a, "uploaded")
    move(as_a, batch, end)
    with pytest.raises(errors.CheckViolation, match="final"):
        move(as_a, batch, "inspected")


def test_batch_must_start_as_uploaded(as_a, org_a):
    with pytest.raises(errors.CheckViolation, match="starts as uploaded"):
        insert(as_a, "upload_batches", organization_id=org_a.org, created_by=org_a.user, state="inspected")


@pytest.mark.parametrize(("before", "state"), [("validated", "previewed"), ("previewed", "confirmed")])
def test_step_needs_its_values(as_a, org_a, before, state):
    batch = batch_at(as_a, org_a, before)
    with pytest.raises(errors.CheckViolation):
        move(as_a, batch, state)


def test_preview_cannot_change_before_confirm(as_a, org_a):
    batch = batch_at(as_a, org_a, "previewed")
    with pytest.raises(errors.CheckViolation, match="fingerprint cannot change"):
        move(as_a, batch, "confirmed", **step_values(org_a, "confirmed"), preview_fingerprint=OTHER_HASH)


# Files


def new_file(connection, tenant, **changes):
    values = {
        "organization_id": tenant.org,
        "upload_batch_id": tenant.rows["upload_batches"],
        "sha256": HASH,
        "size_bytes": 1,
        "file_type": "csv",
        "storage_key": uuid.uuid4().hex,
    }
    return insert(connection, "upload_files", **{**values, **changes})


def test_file_of_exactly_20_mb_is_accepted(as_a, org_a):
    assert new_file(as_a, org_a, size_bytes=20 * 1024 * 1024)


@pytest.mark.parametrize("size", [0, 20 * 1024 * 1024 + 1])
def test_file_size_limit(as_a, org_a, size):
    with pytest.raises(errors.CheckViolation):
        new_file(as_a, org_a, size_bytes=size)


def test_raw_file_expires_after_24_hours_by_default(as_a, org_a):
    file = new_file(as_a, org_a)
    hours = as_a.execute(
        "select extract(epoch from raw_expires_at - created_at) / 3600 from app.upload_files where id = %s", [file]
    ).fetchone()[0]
    assert hours == 24


def test_raw_file_cannot_be_kept_longer(as_a, org_a):
    with pytest.raises(errors.CheckViolation, match="ttl_24h"):
        as_a.execute(
            """insert into app.upload_files
                 (organization_id, upload_batch_id, sha256, size_bytes, file_type, storage_key, raw_expires_at)
               values (%s, %s, %s, 1, 'csv', %s, now() + interval '24 hours 1 second')""",
            [org_a.org, org_a.rows["upload_batches"], HASH, uuid.uuid4().hex],
        )


def test_deletion_time_is_set_once(as_a, org_a):
    file = new_file(as_a, org_a)
    as_a.execute("update app.upload_files set raw_deleted_at = now() where id = %s", [file])
    with pytest.raises(errors.CheckViolation, match="set once"):
        as_a.execute("update app.upload_files set raw_deleted_at = null where id = %s", [file])


# Buyer data


@pytest.mark.parametrize(
    "mapping",
    [{"Buyer": "buyer_name"}, {"Email": "email"}, {}, [], "text", {"a": 1}, {"a": {"b": "order_ref"}}],
    ids=str,
)
def test_mapping_accepts_only_known_fields(as_a, org_a, mapping):
    with pytest.raises(errors.CheckViolation):
        insert(
            as_a,
            "column_mappings",
            organization_id=org_a.org,
            marketplace_account_id=org_a.rows["marketplace_accounts"],
            report_type="orders",
            version=2,
            header_fingerprint=HASH,
            mapping=Jsonb(mapping),
            confirmed_by=org_a.user,
        )


def quarantine(connection, tenant, **values):
    return insert(
        connection,
        "quarantined_lines",
        organization_id=tenant.org,
        upload_file_id=tenant.rows["upload_files"],
        row_number=50,
        reason="unknown_line_type",
        **values,
    )


def test_quarantine_has_only_the_allowed_columns(owner):
    """A new column here must be a deliberate choice, because it could let buyer data in."""
    columns = owner.execute(
        "select column_name from information_schema.columns where table_schema = 'app' and table_name = 'quarantined_lines'"
    ).fetchall()
    assert {row[0] for row in columns} == {
        "id", "organization_id", "upload_file_id", "statement_id", "sheet_number", "row_number", "reason",
        "order_ref", "marketplace_sku", "fee_name", "posted_on", "amount", "currency_text", "created_at",
        "resolution", "resolved_rule_version", "resolved_by", "resolved_at",
    }  # fmt: skip


def test_quarantine_accepts_an_order_reference(as_a, org_a):
    assert quarantine(as_a, org_a, order_ref="123-1234567-1234567", fee_name="Storage fee")


@pytest.mark.parametrize(
    "values",
    [
        {"order_ref": "buyer@example.com"},
        {"order_ref": "Sample Buyer"},
        {"order_ref": "+971500000000"},
        {"fee_name": "Refund to buyer@example.com"},
        {"marketplace_sku": "buyer@example.com"},
        {"currency_text": "buyer@example.com"},
    ],
    ids=str,
)
def test_quarantine_refuses_buyer_data(as_a, org_a, values):
    with pytest.raises(errors.CheckViolation):
        quarantine(as_a, org_a, **values)


# Statement lines


def statement_line(connection, tenant, **changes):
    values = {
        "organization_id": tenant.org,
        "statement_id": tenant.rows["statements"],
        "upload_file_id": tenant.rows["upload_files"],
        "row_number": 50,
        "line_type": "fee",
        "posted_on": "2026-11-30",
        "amount_ex_vat": "100",
        "vat_amount": "5",
        "amount_inc_vat": "105",
        "vat_source": "statement",
        "vat_treatment": "standard",
        "currency": "AED",
    }
    return insert(connection, "statement_lines", **{**values, **changes})


def test_line_just_after_midnight_in_the_uae_belongs_to_the_next_day(as_a, org_a):
    late = "2026-11-30T20:00:00Z"
    with pytest.raises(errors.CheckViolation, match="uae_date"), as_a.transaction():
        statement_line(as_a, org_a, posted_at=late, posted_on="2026-11-30")
    assert statement_line(as_a, org_a, posted_at=late, posted_on="2026-12-01")


@pytest.mark.parametrize(
    "changes",
    [
        {"amount_inc_vat": "105.0001"},
        {"vat_amount": None},
        {"vat_source": None},
        {"vat_treatment": "unknown"},
        {"currency": "usd"},
        {"amount_ex_vat": "NaN", "amount_inc_vat": "NaN"},
    ],
    ids=str,
)
def test_invalid_statement_line_is_refused(as_a, org_a, changes):
    with pytest.raises(errors.CheckViolation):
        statement_line(as_a, org_a, **changes)


def test_unknown_vat_stays_empty(as_a, org_a):
    assert statement_line(as_a, org_a, vat_treatment="unknown", amount_ex_vat=None, vat_amount=None, vat_source=None)


# Calculation results


def finish_run(connection, tenant, results) -> None:
    run = insert(connection, "calculation_runs", organization_id=tenant.org, engine_version="1", rules_version="1")
    connection.execute(
        """update app.calculation_runs
           set status = 'succeeded', finished_at = now(), test_outcomes = '{}', results = %s where id = %s""",
        [Jsonb(results), run],
    )


@pytest.mark.parametrize("results", [{"a": 1}, {"a": 1.5}, {"a": [{"b": 2}]}], ids=str)
def test_results_refuse_json_numbers(as_a, org_a, results):
    with pytest.raises(errors.CheckViolation, match="no_json_numbers"):
        finish_run(as_a, org_a, results)


def test_finished_run_cannot_change(as_a, org_a):
    finish_run(as_a, org_a, {"net_sales": "1.50", "lines": ["2.00"], "cogs": None})
    with pytest.raises(errors.CheckViolation, match="finished"):
        as_a.execute("update app.calculation_runs set status = 'failed' where status = 'succeeded'")
