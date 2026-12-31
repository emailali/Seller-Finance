"""Preview, Confirm and Process: only what a member confirmed is saved, once, and all of it or nothing."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal as D

import pytest
from app import importing
from test_identification import (
    NOON_NOTED,
    NOON_PAYOUTS,
    NOON_STATEMENT,
    ORDERS,
    SETTLEMENT,
    add_account,
    identify,
    inspected,
    map_columns,
)
from test_inspection import pack, parts
from test_uploads import cancel, get, refused, stored
from test_validation import DEMO, FACTS, LINES, line, noon, ready, report, validate

pytestmark = pytest.mark.usefixtures("held_as_before")

ODD = line("Order", "ItemPrice", "Eid Surprise", "3.25")
FILE = report(SETTLEMENT, [FACTS, *LINES, ODD])


def preview(person, upload):
    return person.post(f"/v1/uploads/{upload}/preview")


def confirm(person, upload, fingerprint, key=None, **more):
    """With the currency that the preview shows, as the screen sends it."""
    known = person.get(f"/v1/uploads/{upload}").json().get("currency")
    return person.post(
        f"/v1/uploads/{upload}/confirm",
        json={"preview_fingerprint": fingerprint, "currency": known} | more,
        headers={"Idempotency-Key": key or str(uuid.uuid4())},
    )


def previewed(person, content=FILE, marketplace="amazon_ae", **more) -> tuple[str, dict]:
    upload = ready(person, content, marketplace, **more)
    assert validate(person, upload).json()["upload"]["state"] == "validated"
    response = preview(person, upload)
    assert response.status_code == 200, response.text
    assert response.json()["upload"]["state"] == "previewed"
    return upload, response.json()


def saved(person, content=FILE, marketplace="amazon_ae", **more) -> tuple[str, dict]:
    upload, shown = previewed(person, content, marketplace, **more)
    response = confirm(person, upload, shown["preview_fingerprint"])
    assert response.status_code == 200, response.text
    return upload, response.json()


def rows(owner, table, upload, columns):
    source = "s.upload_batch_id" if table == "statements" else "f.upload_batch_id"
    join = {
        "statements": "app.statements s",
        "payouts": "app.payouts p join app.statements s on s.id = p.statement_id",
    }.get(table, f"app.{table} t join app.upload_files f on f.id = t.upload_file_id")
    source = "s.upload_batch_id" if table == "payouts" else source
    return owner.execute(f"select {columns} from {join} where {source} = %s order by 1, 2", [upload]).fetchall()


def nothing_saved(owner, upload):
    for table in ("statements", "payouts", "statement_lines", "order_lines", "quarantined_lines"):
        assert rows(owner, table, upload, "1, 2") == [], table


def test_the_preview_shows_both_sides_and_saves_nothing(owner_browser, owner, raw_folder):
    upload, body = previewed(owner_browser)
    assert (body["rows"]["read"], body["rows"]["converted"], body["rows"]["held_for_review"]) == (6, 4, 1)
    assert [total["line_type"] for total in body["converted"]["totals"]] == ["fee", "reserve_held", "sale", "vat"]
    (reason,) = body["held_for_review"]["reasons"]
    assert (reason["reason"], reason["rows"], reason["amount"]) == ("unknown_line_type", 1, "3.25")
    assert body["replaces"] == {"statements": [], "order_lines": 0, "side_records": 0}
    (dropped,) = body["dropped_columns"]
    assert "shipment-id" in dropped["headers"] and "amount" not in dropped["headers"]
    nothing_saved(owner, upload)
    assert len(stored(raw_folder)) == 1
    assert preview(owner_browser, upload).json() == body, "it can be opened again"
    refused(owner_browser.get(f"/v1/uploads/{upload}/result"), 409, "was not saved")


CHECKS = "line_completeness lines_saved_as_shown held_rows_saved_as_shown orders_saved_as_shown vat_arithmetic"
CHECKS += " side_records_saved_as_shown"
OUTCOMES = dict.fromkeys(CHECKS.split(), "passed")


def test_what_was_confirmed_is_saved(owner_browser, owner, raw_folder):
    upload, shown = previewed(owner_browser)
    body = confirm(owner_browser, upload, shown["preview_fingerprint"]).json()
    assert body["upload"]["state"] == "processed"
    for part in ("rows", "converted", "held_for_review", "to_check_on_a_live_export", "report_type"):
        assert body[part] == shown[part], part
    assert owner_browser.get(f"/v1/uploads/{upload}/result").json() == body
    assert stored(raw_folder) == []
    assert all(file["raw_deleted_at"] for file in body["upload"]["files"])

    ((statement, ref, start, end, total, from_rows),) = rows(
        owner, "statements", upload, "id, statement_ref, period_start, period_end, stated_total, period_is_from_rows"
    )
    assert (ref, start, end, total) == ("S-1", date(2026, 1, 1), date(2026, 1, 14), D("82.5"))
    assert from_rows is False
    lines = rows(
        owner,
        "statement_lines",
        upload,
        "row_number, line_type, amount_inc_vat, fee_name, order_ref, posted_on, vat_treatment, vat_amount, statement_id",
    )
    day = date(2026, 1, 5)
    assert lines == [
        (3, "sale", D(100), "Principal", "404-1", day, "standard", D(0), statement),
        (4, "vat", D(5), "Tax", "404-1", day, "standard", D(5), statement),
        (5, "fee", D(-15), "Commission", "404-1", day, "unknown", None, statement),
        (6, "reserve_held", D("-7.5"), "Current Reserve Amount", None, day, "out_of_scope", None, statement),
    ]
    held = rows(
        owner, "quarantined_lines", upload, "row_number, reason, fee_name, amount, marketplace_sku, t.statement_id"
    )
    assert held == [(7, "unknown_line_type", "Order / ItemPrice / Eid Surprise", D("3.25"), "CUP", statement)]
    assert rows(owner, "payouts", upload, "payout_ref, amount, paid_on") == [("S-1", D("82.5"), date(2026, 1, 16))]
    run = owner.execute(
        "select status, test_outcomes from app.calculation_runs where upload_batch_id = %s", [upload]
    ).fetchall()
    assert run == [("succeeded", OUTCOMES | {"statement_balance": {"S-1": "failed"}})]
    events = owner.execute(
        "select event_type from app.audit_events where entity_id = %s order by created_at", [upload]
    ).fetchall()
    assert {"upload.previewed", "upload.processing", "upload.processed"} <= {event for (event,) in events}


def test_only_the_shown_preview_can_be_confirmed(owner_browser, owner):
    upload, _ = previewed(owner_browser)
    refused(confirm(owner_browser, upload, "0" * 64), 409, "not the preview")
    refused(confirm(owner_browser, upload, "nonsense"), 422)
    refused(owner_browser.post(f"/v1/uploads/{upload}/confirm", json={"preview_fingerprint": "0" * 64}), 422)
    nothing_saved(owner, upload)


def test_the_steps_have_an_order(owner_browser):
    upload = inspected(owner_browser, FILE)
    refused(preview(owner_browser, upload), 409, "not ready")
    refused(confirm(owner_browser, upload, "0" * 64), 409, "not ready")
    upload, shown = previewed(owner_browser, FILE + b"\n")
    refused(validate(owner_browser, upload), 409, "past this step")
    cancel(owner_browser, upload)
    refused(confirm(owner_browser, upload, shown["preview_fingerprint"]), 409, "has ended")


def test_a_retry_saves_once(owner_browser, owner):
    upload, shown = previewed(owner_browser)
    first = confirm(owner_browser, upload, shown["preview_fingerprint"], "the-same-key")
    again = confirm(owner_browser, upload, shown["preview_fingerprint"], "the-same-key")
    assert again.json() == first.json()
    assert len(rows(owner, "statement_lines", upload, "row_number, component")) == 4
    refused(confirm(owner_browser, upload, shown["preview_fingerprint"]), 409, "has ended")
    refused(confirm(owner_browser, upload, "0" * 64, "the-same-key"), 409, "something else")
    other, shown = previewed(owner_browser, FILE + b"\n\n")
    refused(confirm(owner_browser, other, shown["preview_fingerprint"], "the-same-key"), 409, "something else")
    cancel(owner_browser, other)


def test_a_double_click_saves_once(owner_browser, owner):
    upload, shown = previewed(owner_browser)
    with ThreadPoolExecutor(4) as pool:
        answers = list(
            pool.map(lambda _: confirm(owner_browser, upload, shown["preview_fingerprint"], "one-click"), range(4))
        )
    assert {answer.status_code for answer in answers} <= {200, 409, 503}
    assert any(answer.status_code == 200 for answer in answers)
    assert len(rows(owner, "statements", upload, "id, statement_ref")) == 1
    assert confirm(owner_browser, upload, shown["preview_fingerprint"], "one-click").status_code == 200


def test_an_error_while_saving_leaves_nothing_behind(owner_browser, owner, monkeypatch, raw_folder):
    upload, shown = previewed(owner_browser)
    insert = importing._insert

    def broken(connection, table, columns, values):
        if table == "quarantined_lines":
            raise RuntimeError("planted")
        insert(connection, table, columns, values)

    monkeypatch.setattr(importing, "_insert", broken)
    assert confirm(owner_browser, upload, shown["preview_fingerprint"], "try-again").status_code == 500
    nothing_saved(owner, upload)
    assert get(owner_browser, upload)["state"] == "previewed"
    assert len(stored(raw_folder)) == 1
    monkeypatch.setattr(importing, "_insert", insert)
    assert confirm(owner_browser, upload, shown["preview_fingerprint"], "try-again").status_code == 200


def test_new_rules_after_the_preview_are_not_saved_silently(owner_browser, owner, monkeypatch):
    from app import validation

    upload, shown = previewed(owner_browser)
    monkeypatch.setattr(validation, "RULES_VERSION", "later")
    refused(confirm(owner_browser, upload, shown["preview_fingerprint"]), 409, "no longer the same")
    refused(preview(owner_browser, upload), 409, "no longer the same")
    nothing_saved(owner, upload)


def test_a_newer_download_of_a_statement_replaces_the_old_one(owner_browser, owner):
    first, _ = saved(owner_browser)
    waiting, waiting_preview = previewed(owner_browser, FILE + b"\n")
    second, shown = previewed(owner_browser, report(SETTLEMENT, [FACTS, *LINES]))
    assert shown["replaces"]["statements"] == [
        {"statement_ref": "S-1", "lines": 4, "total": "82.50", "currency": "AED"}
    ]
    body = confirm(owner_browser, second, shown["preview_fingerprint"]).json()
    assert body["replaced"] == shown["replaces"]
    live = owner.execute(
        """select upload_batch_id::text from app.statements where statement_ref = 'S-1' and superseded_at is null
           and upload_batch_id = any(%s::uuid[])""",
        [[first, second]],
    ).fetchall()
    assert live == [(second,)], "it counts once"
    assert len(rows(owner, "statement_lines", first, "row_number, component")) == 4, "the old lines are kept"
    # The third upload was previewed when another statement was live, so its preview no longer says what would happen
    refused(confirm(owner_browser, waiting, waiting_preview["preview_fingerprint"]), 409, "no longer the same")
    cancel(owner_browser, waiting)


def test_the_same_file_in_two_uploads_is_saved_once(owner_browser):
    whole = report(SETTLEMENT, [FACTS, *LINES])
    first, one = previewed(owner_browser, whole)
    second, two = previewed(owner_browser, whole)
    assert confirm(owner_browser, first, one["preview_fingerprint"]).status_code == 200
    refused(confirm(owner_browser, second, two["preview_fingerprint"]), 409, "saved by another upload")


def test_orders_are_saved_as_printed_and_replaced_by_newer_ones(owner_browser, owner):
    def order(ref, price, sku="CUP"):
        base = {"amazon-order-id": ref, "purchase-date": "2026-01-05T21:00:00+00:00", "order-status": "Shipped"}
        return base | {"sku": sku, "quantity": "2", "currency": "AED", "item-price": price, "item-tax": "1"}

    first, _ = saved(
        owner_browser, report(ORDERS, [order("404-1", "50"), order("404-2", "60"), order("404-2", "7", "LID")])
    )
    columns = "order_ref, amount_inc_vat, amount_ex_vat, vat_amount, printed_vat, price_includes_vat, sold_on"
    assert rows(owner, "order_lines", first, columns)[0] == (
        "404-1",
        D(50),
        None,
        None,
        D(1),
        None,
        date(2026, 1, 6),
    ), "nothing claims to know whether VAT is in the price"
    _, body = saved(owner_browser, report(ORDERS, [order("404-2", "61"), order("404-3", "70")]))
    assert body["replaced"] == {"statements": [], "order_lines": 1, "side_records": 0}
    live = "order_ref, marketplace_sku, superseded_at is null"
    assert rows(owner, "order_lines", first, live) == [
        ("404-1", "CUP", True),
        ("404-2", "CUP", False),
        ("404-2", "LID", True),
    ]


def transaction(day, kind="Order", total="90", ref="R-1"):
    amounts = {"Net Proceeds": "100", "Referral Fee including VAT": "-10"} if kind == "Order" else {}
    base = {"Reference Nr": ref, "Transaction Date": day, "Transaction Type": kind, "Currency": "AED", "Total": total}
    return base | amounts


def test_an_overlapping_export_without_statement_numbers_counts_once(owner_browser, owner):
    first, _ = saved(
        owner_browser,
        report(
            NOON_NOTED,
            [transaction("2026-01-01"), transaction("2026-01-20"), transaction("2026-01-20", "Payment", "-90")],
            ",",
        ),
        "noon",
    )
    ((ref, count),) = owner.execute(
        """select s.statement_ref, count(l.id) from app.statements s join app.statement_lines l on l.statement_id = s.id
           where s.upload_batch_id = %s group by 1""",
        [first],
    ).fetchall()
    assert (ref, count) == ("export-20260101-20260120", 4)
    assert rows(owner, "payouts", first, "payout_ref, amount") == [("R-1", D(-90))]
    names = rows(owner, "statement_lines", first, "row_number, component, fee_name")
    assert names[1] == (2, 2, "Referral fee including VAT")

    days = ("2026-01-10", "2026-01-20", "2026-01-31")
    second, body = saved(owner_browser, report(NOON_NOTED, [transaction(day) for day in days], ","), "noon")
    assert body["rows"] == {"read": 3, "converted": 1, "ignored": {"already_imported": 1}, "held_for_review": 1}
    assert body["held_for_review"]["items"][0]["reason"] == "period_already_imported"
    ((_, start, end),) = rows(owner, "statements", second, "statement_ref, period_start, period_end")
    assert (start, end) == (date(2026, 1, 31), date(2026, 1, 31))


def test_a_payout_summary_does_not_replace_the_statement(owner_browser, owner):
    statement, _ = saved(owner_browser, report(NOON_STATEMENT, [noon("Order", "100", "-10", "", "90")], ","), "noon")
    row = {"Payout ID": "P-1", "Period Start": "2026-01-01", "Period End": "2026-01-31", "Payout Date": "2026-02-02"}
    row |= {"Currency": "AED", "Total Sales (AED)": "90", "Net Payout Amount (AED)": "90"}
    content = report(NOON_PAYOUTS, [row, row], ",")
    summary, body = saved(owner_browser, content, "noon")
    assert body["held_for_review"]["items"][0]["reason"] == "duplicate_payout"
    assert rows(owner, "statements", summary, "statement_ref, period_end") == [("payout-P-1", date(2026, 1, 31))]
    assert rows(owner, "payouts", summary, "payout_ref, paid_on") == [("P-1", date(2026, 2, 2))]
    assert rows(owner, "statements", statement, "statement_ref, superseded_at") == [("P-1", None)]


def sheet(facts, lines, headers=SETTLEMENT):
    def cells(values):
        texts = "".join(f'<c t="inlineStr"><is><t>{value}</t></is></c>' for value in values)
        return f"<row>{texts}</row>"

    return "".join(map(cells, [headers, *([row.get(name, "") for name in headers] for row in [facts, *lines])]))


def test_each_report_of_a_workbook_can_be_saved_with_an_upload_of_its_own(owner_browser, owner):
    order = dict.fromkeys(ORDERS, "") | {
        "amazon-order-id": "A-1", "purchase-date": "2026-01-15", "order-status": "Shipped", "sku": "SKU-1",
        "quantity": "1", "currency": "AED", "item-price": "10.00", "item-tax": "0.50",
    }  # fmt: skip
    book = pack(
        parts({"Money": sheet(FACTS, LINES), "Orders": sheet(order, [], ORDERS), "Notes": sheet({}, [], ["a", "b"])})
    )
    account = add_account(owner_browser, "amazon_ae")

    def identified(kind):
        upload = inspected(owner_browser, book, file_type="xlsx")
        return upload, identify(owner_browser, upload, account, report_type=kind).json()["upload"]

    found = identify(owner_browser, inspected(owner_browser, book, file_type="xlsx"), account).json()
    assert found["report_type"] == "amazon_ae_settlement_v2", "the money first, and the member can switch"
    for kind, unused in (
        ("amazon_ae_settlement_v2", [("Orders", "amazon_ae_all_orders"), ("Notes", None)]),
        ("amazon_ae_all_orders", [("Money", "amazon_ae_settlement_v2"), ("Notes", None)]),
    ):
        upload, now = identified(kind)
        assert (now["state"], now["report_type"]) == ("identified", kind)
        map_columns(owner_browser, upload)
        validate(owner_browser, upload)
        shown = preview(owner_browser, upload).json()
        assert [(s["sheet"], s["report_type"]) for s in shown["unused_sheets"]] == unused
        assert confirm(owner_browser, upload, shown["preview_fingerprint"]).status_code == 200
        assert identified(kind)[1]["state"] == "inspected", "it asks before it replaces what is saved"


def test_the_preview_names_the_missing_columns(owner_browser):
    headers = [header for header in SETTLEMENT if header != "sku"]
    _, body = previewed(owner_browser, report(headers, [FACTS, *LINES]))
    (lacking,) = body["missing_columns"]
    assert (lacking["sheet"], lacking["headers"]) == (None, ["sku"])
    assert previewed(owner_browser)[1]["missing_columns"] == body["unused_sheets"] == []


def test_the_same_row_number_on_two_sheets(owner_browser, owner):
    second = [row | {"settlement-id": "S-2"} for row in [FACTS, *LINES, ODD]]
    book = pack(parts({"One": sheet(FACTS, [*LINES, ODD]), "Two": sheet(second[0], second[1:])}))
    upload, _ = saved(owner_browser, book, file_type="xlsx")
    lines = rows(owner, "statement_lines", upload, "sheet_number, row_number")
    assert lines == [(sheet, row) for sheet in (1, 2) for row in (3, 4, 5, 6)]
    assert rows(owner, "quarantined_lines", upload, "sheet_number, row_number") == [(1, 7), (2, 7)]


def test_rows_that_the_database_could_refuse_are_saved_or_held(owner_browser, owner):
    strange = [
        line("Order", "ItemPrice", "Principal", "1.00", sku="MUG@HOME"),
        line("Order", "ItemPrice", "x" * 200, "1.00", sku="MUG@HOME"),
        line("Order", "ItemPrice", "me@example.com", "1.00", sku="y" * 101),
        line("Order", "ItemPrice", "Principal", "1.00", currency="US Dollars!"),
        line("Order", "ItemPrice", "Principal", "1.00", currency="usd"),
        line("Order", "ItemPrice", "Principal", "1.00", settlement_id="not a number"),
    ]
    upload, body = saved(owner_browser, report(SETTLEMENT, [FACTS, *strange]), currency="AED")
    # A statement that names no currency is in the one that the member said
    assert (body["rows"]["converted"], body["rows"]["held_for_review"]) == (2, 4)
    held = rows(
        owner, "quarantined_lines", upload, "row_number, marketplace_sku, currency_text, t.statement_id is null"
    )
    assert held == [
        (4, None, None, False),
        (5, None, None, False),
        (6, "CUP", None, False),
        (7, "CUP", "usd", False),
    ]
    assert "example.com" not in json.dumps(body)


def test_who_may_save_and_read(owner_browser, join, browser, new_organization):
    upload, shown = previewed(owner_browser)
    fingerprint = shown["preview_fingerprint"]
    new_organization("Other shop", "stranger@example.com")
    stranger, viewer = browser(), join("viewer")
    stranger.sign_in("stranger@example.com")
    for person, status in ((viewer, 403), (stranger, 404)):
        refused(preview(person, upload), status)
        refused(confirm(person, upload, fingerprint), status)
    assert confirm(join("accountant"), upload, fingerprint).status_code == 200
    assert viewer.get(f"/v1/uploads/{upload}/result").status_code == 200
    refused(stranger.get(f"/v1/uploads/{upload}/result"), 404)


def test_a_row_without_a_date_is_saved_without_one(owner_browser, owner):
    upload, _ = saved(owner_browser, DEMO)
    assert rows(owner, "statement_lines", upload, "row_number, posted_on, posted_at") == [
        (number, None, None) for number in (2, 3, 4)
    ]
    ((start, end),) = rows(owner, "statements", upload, "period_start, period_end")
    assert (start, end) == (date(2026, 12, 1), date(2026, 12, 14))
