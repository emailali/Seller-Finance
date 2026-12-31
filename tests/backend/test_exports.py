"""Downloads: what a spreadsheet program may run, what the files add up to, and who gets them (Day 27)."""

import csv
import io
import uuid
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from app import exports
from app.errors import AppError
from app.exports import EVERYTHING_PER_ORGANIZATION, PER_MEMBER, RECORDS, TABLES, cell, write_csv
from test_analytics import JANUARY, analytics
from test_expenses import create as create_expense
from test_held_rows import FILE, decide, done, reopen
from test_identification import NOON_NOTED, SETTLEMENT
from test_importing import saved, transaction
from test_payouts import confirm, one
from test_profit_errors import save_month
from test_validation import FACTS, LINES, report

pytestmark = pytest.mark.usefixtures("held_as_before")


def download(person, kind, expected=200, **query):
    response = person.get(f"/v1/exports/{kind}", params=JANUARY | query)
    assert response.status_code == expected, response.text
    return response


def read(content: bytes) -> list[dict[str, str]]:
    assert content.startswith(b"\xef\xbb\xbf"), "Excel needs the mark to read Arabic text"
    return list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline="")))


def table(person, kind, **query):
    return read(download(person, kind, **query).content)


def total(rows, column) -> Decimal:
    return sum((Decimal(row[column]) for row in rows if row[column]), Decimal(0))


# Cells


@pytest.mark.parametrize("start", list("=+-@\t\r\n＝＋－＠") + [" =", "  +", "\u00a0@", "\t =", "\n-"])
def test_text_that_starts_like_a_formula_does_not_run(start):
    written = cell(start + 'HYPERLINK("http://x","y")')
    assert written.startswith("\"'" + start), "a quote mark comes first, inside the double quotes"
    assert next(csv.reader(io.StringIO(written, newline="")))[0] == "'" + start + 'HYPERLINK("http://x","y")'


@pytest.mark.parametrize(
    "value", ["Referral fee", "406-1234567-1234567", "a=b", "عمولة", 'say "hi", twice', "a\nb", ""]
)
def test_other_text_stays_as_it_is(value):
    assert next(csv.reader(io.StringIO(cell(value), newline="")), [""])[0] == value


@pytest.mark.parametrize(
    "value, written",
    [
        (Decimal("-12.5"), "-12.50"), (Decimal("0"), "0.00"), (Decimal("-0.00"), "0.00"), (Decimal("1E+3"), "1000.00"),
        (Decimal("1.2345"), "1.2345"), (Decimal("1.2300"), "1.23"), (Decimal("1.2340"), "1.234"),
        (Decimal("99999999999999.9999"), "99999999999999.9999"), (None, ""), (True, "Yes"), (3, "3"),
        (date(2026, 1, 2), "2026-01-02"), (datetime(2026, 1, 2, 3, 4, tzinfo=UTC), "2026-01-02T03:04:00+00:00"),
    ],
)  # fmt: skip
def test_amounts_stay_numbers_and_are_never_rounded(value, written):
    assert cell(value) == written


@pytest.mark.parametrize("value", [1.5, b"x", ["x"], {"a": 1}])
def test_a_type_that_nobody_thought_of_is_refused(value):
    with pytest.raises(TypeError):
        cell(value)


def test_a_row_must_fit_the_header_and_the_limit():
    with pytest.raises(ValueError):
        write_csv(io.BytesIO(), (["A", "B"], [["only one"]]))
    with pytest.raises(AppError) as problem:
        write_csv(io.BytesIO(), (["A"], [["1"], ["2"], ["3"]]), limit=2)
    assert problem.value.status_code == 422 and "shorter date range" in problem.value.detail


# What the files say


def test_the_lines_add_up_to_the_net_payout(owner_browser):
    save_month(owner_browser)
    rows = table(owner_browser, "statement-lines")
    assert {row["Counts in the figures"] for row in rows} == {"Yes"}
    figures = analytics(owner_browser)["figures"]
    assert total(rows, "Amount with VAT (AED)") == Decimal(figures["net_payout"]["amount"]) != 0
    noon = table(owner_browser, "statement-lines", marketplace="noon")
    assert {row["Marketplace"] for row in noon} == {"noon"} and len(noon) < len(rows)


def test_held_rows_are_in_a_file_of_their_own_until_a_member_decides(owner_browser):
    upload, _ = saved(owner_browser, FILE)
    before = table(owner_browser, "statement-lines")
    waiting = table(owner_browser, "held-rows")
    assert waiting and {row["State"] for row in waiting} == {"Waiting, in no figure"}
    assert all(row["Why it is held"].endswith(".") for row in waiting)
    done(decide(owner_browser, upload, 8))
    after = table(owner_browser, "statement-lines")
    added = [line for line in after if line["Where it comes from"] != "Report"]
    assert len(after) == len(before) + 1 and len(added) == 1
    assert added[0]["Where it comes from"] == "Held row, classified by hand"
    assert total(after, "Amount with VAT (AED)") == Decimal(analytics(owner_browser)["figures"]["net_payout"]["amount"])
    decided = [line for line in table(owner_browser, "held-rows") if line["State"] == "Decided"]
    assert len(decided) == 1 and decided[0]["Decided amount (AED)"] == added[0]["Amount with VAT (AED)"]
    done(reopen(owner_browser, upload, 8))
    assert table(owner_browser, "statement-lines") == before, "a decision that is taken back is in no file"


def test_a_statement_belongs_to_the_day_it_ends_on(owner_browser):
    save_month(owner_browser)
    for kind in ("statement-lines", "payouts"):
        assert table(owner_browser, kind, **{"from": "2025-12-01", "to": "2026-01-10"}) == []
        assert table(owner_browser, kind, **{"from": "2026-02-01", "to": "2026-02-28"}) == []


def test_rows_that_another_report_repeats_are_marked(owner_browser):
    save_month(owner_browser)
    export = report(NOON_NOTED, [transaction("2026-01-31")], ",")
    saved(owner_browser, export, "noon")
    rows = table(owner_browser, "statement-lines")
    counted = [row for row in rows if row["Counts in the figures"] == "Yes"]
    assert {row["Counts in the figures"] for row in rows} == {"Yes", "No, another report has the same money"}
    net = analytics(owner_browser)["figures"]["net_payout"]["amount"]
    assert total(counted, "Amount with VAT (AED)") == Decimal(net) != total(rows, "Amount with VAT (AED)")


def test_payouts_products_and_orders_are_those_of_the_pages(owner_browser):
    save_month(owner_browser)
    confirm(owner_browser, one(owner_browser), "570.00")
    listed = table(owner_browser, "payouts")
    page = owner_browser.get("/v1/payouts", params=JANUARY).json()
    assert [row["Payout"] for row in listed] == [row["payout_ref"] for row in page["payouts"]]
    amazon = next(row for row in listed if row["Payout"] == "S-1")
    assert (amazon["Bank"], amazon["Received (AED)"], amazon["Received less expected (AED)"]) == (
        "Differs", "570.00", "-3.25",
    )  # fmt: skip
    found = table(owner_browser, "products")
    products = owner_browser.get("/v1/products", params=JANUARY).json()["products"]
    assert len(found) == len(products) > 0
    assert total(found, "Contribution, lowest (AED)") == sum(Decimal(one["contribution"]["lowest"]) for one in products)
    orders = table(owner_browser, "orders")
    assert {row["Marketplace"] for row in orders} == {"amazon_ae", "noon"}
    assert {row["Marketplace"] for row in table(owner_browser, "orders", marketplace="noon")} == {"noon"}
    strip = owner_browser.get("/v1/analytics/orders", params=JANUARY).json()["strip"]
    assert len(orders) == sum(stage["items"] for stage in strip["stages"]) > 0
    assert total(orders, "Paid in this range (AED)") == sum(Decimal(stage["net_in_range"]) for stage in strip["stages"])


def test_expenses_of_the_range(owner_browser):
    create_expense(owner_browser, description="=cmd|' /C calc'!A0", date="2026-01-05", amount="10.50", note="-1+2")
    create_expense(owner_browser, description="Later", date="2026-02-01")
    (row,) = table(owner_browser, "expenses")
    assert (row["Description"], row["Note"], row["Amount (AED)"]) == ("'=cmd|' /C calc'!A0", "'-1+2", "10.50")
    raw = download(owner_browser, "expenses").text
    assert "\"'=cmd|" in raw and ',"=cmd' not in raw


def test_an_empty_range_is_a_file_with_only_the_header(owner_browser):
    for kind in TABLES:
        response = download(owner_browser, kind)
        assert read(response.content) == [] and response.text.count("\r\n") == 1


def test_labels_from_a_marketplace_are_escaped(owner_browser):
    lines = [LINES[0] | {"order-id": "=1+1"}, *LINES[1:]]
    saved(owner_browser, report(SETTLEMENT, [FACTS, *lines]))
    for kind in ("statement-lines", "held-rows", "orders"):
        for row in table(owner_browser, kind):
            assert not any(text.lstrip()[:1] in ("=", "+", "@") for text in row.values()), row


# The ZIP file


def unzip(response) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        return {name: archive.read(name) for name in archive.namelist()}


def test_everything_holds_every_table_and_no_secret(owner_browser, owner):
    save_month(owner_browser)
    create_expense(owner_browser, description="Rent")
    response = owner_browser.get("/v1/exports/everything")
    assert response.status_code == 200 and response.headers["content-type"] == "application/zip"
    files = unzip(response)
    assert set(files) == {"README.txt", *(f"{name}.csv" for name in RECORDS)}
    counts = {
        name: owner.execute(
            f"select count(*) from app.{RECORDS[name][0]} where organization_id = %s", [owner_browser.organization_id]
        ).fetchone()[0]
        for name in RECORDS
    }
    # The download itself is a security event, and was added after the file was written
    assert {name: len(read(files[f"{name}.csv"])) for name in RECORDS} == counts | {
        "security-events": counts["security-events"] - 1
    }
    assert counts["statement-lines"] and counts["expenses"]
    assert b"storage_key" not in b"".join(files.values()) and b"owner@example.com" not in b"".join(files.values())


def test_a_new_table_must_be_added_to_everything_or_left_out_on_purpose(owner):
    left_out = {
        "organizations",  # only the name, which the person knows
        "sessions",  # hashes of sign-ins
        "column_mappings",  # how the app read a file
        "calculation_runs",  # how the app read a file
    }
    tables = {name for (name,) in owner.execute("select tablename from pg_tables where schemaname = 'app'")}
    assert tables - left_out == {found[0] for found in RECORDS.values()}


# Who gets what


def test_another_organization_gets_nothing_of_it(owner_browser, browser, new_organization):
    save_month(owner_browser)
    create_expense(owner_browser, date="2026-01-05")
    stranger = browser()
    new_organization("Other shop", "stranger@example.com")
    stranger.sign_in("stranger@example.com")
    for kind in TABLES:
        assert table(stranger, kind) == [], kind
    for name, content in unzip(stranger.get("/v1/exports/everything")).items():
        if name.endswith(".csv") and name != "members.csv":
            assert all(row.get("event_type") for row in read(content)), name


def test_a_viewer_gets_the_files_of_the_pages_and_only_an_owner_gets_everything(join, browser):
    viewer, accountant = join("viewer"), join("accountant")
    assert download(viewer, "orders").status_code == 200
    for person in (viewer, accountant):
        assert person.get("/v1/exports/everything").status_code == 403
    assert browser().get("/v1/exports/orders", params=JANUARY).status_code == 401
    assert browser().get("/v1/exports/everything").status_code == 401


def test_every_download_is_a_security_event(owner_browser, owner):
    create_expense(owner_browser, date="2026-01-05")
    download(owner_browser, "expenses")
    events = owner.execute(
        "select details from app.audit_events where organization_id = %s and event_type = 'export.created'",
        [owner_browser.organization_id],
    ).fetchall()
    assert events == [
        (
            {
                "kind": "expenses",
                "from": JANUARY["from"],
                "to": JANUARY["to"],
                "marketplace": "all",
                "currency": "AED",
                "rows": "1",
            },
        )
    ]


def test_the_answer_is_a_file_that_nothing_keeps(owner_browser):
    response = download(owner_browser, "orders")
    assert response.headers["content-disposition"] == (
        f'attachment; filename="ledgerpulse-orders-{JANUARY["from"]}-to-{JANUARY["to"]}.csv"'
    )
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["cache-control"] == "no-store" and response.headers["x-robots-tag"] == "noindex"
    assert int(response.headers["content-length"]) == len(response.content)


@pytest.mark.parametrize("query", [{"from": "2026-02-01"}, {"from": "1990-01-01"}, {"marketplace": "ebay"}])
def test_a_wrong_question_is_refused(owner_browser, query):
    download(owner_browser, "orders", 422, **query)


def test_an_unknown_file_is_refused(owner_browser):
    download(owner_browser, "sessions", 422)


# Too much


def test_too_many_rows_is_an_error_and_never_half_a_file(owner_browser, monkeypatch, owner):
    save_month(owner_browser)
    monkeypatch.setattr(exports.write_csv, "__defaults__", (2,))
    response = download(owner_browser, "statement-lines", 422)
    assert "more than 2 rows" in response.json()["detail"]
    assert not owner.execute(
        "select 1 from app.audit_events where organization_id = %s and event_type = 'export.created'",
        [owner_browser.organization_id],
    ).fetchall()


def test_too_many_downloads(owner_browser, api, join):
    for _ in range(EVERYTHING_PER_ORGANIZATION):
        assert owner_browser.get("/v1/exports/everything").status_code == 200
    refused = owner_browser.get("/v1/exports/everything")
    assert refused.status_code == 429 and int(refused.headers["retry-after"]) > 0
    for _ in range(PER_MEMBER - EVERYTHING_PER_ORGANIZATION):
        api.state.export_limits.count(fake_member(owner_browser))
    download(owner_browser, "orders", 429)
    download(join("viewer"), "orders")


def fake_member(person):
    me = person.get("/v1/auth/me").json()

    class Known:
        organization_id = uuid.UUID(me["active_organization_id"])
        user_id = uuid.UUID(me["user"]["id"])

    return Known()


def test_only_a_few_at_once_and_a_failed_one_gives_its_place_back(owner_browser, api, monkeypatch):
    limits = api.state.export_limits
    monkeypatch.setitem(exports.TABLES, "orders", lambda asked: (["A"], [["x", "y"]]))
    download(owner_browser, "orders", 500)
    places = [limits._places.acquire(blocking=False) for _ in range(exports.AT_ONCE + 1)]
    assert places == [True] * exports.AT_ONCE + [False]
    monkeypatch.setattr(limits._places, "acquire", lambda timeout: False)
    assert download(owner_browser, "expenses", 503).headers["retry-after"] == "60"
