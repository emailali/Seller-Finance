"""Noon's "Orders & Prices" export has the price of one unit, the value of the row and what the customer paid."""

import json
from decimal import Decimal as D

from test_flexible_uploads import account_of, by_hand, read, save
from test_held_rows import done
from test_identification import identify, inspected, map_columns
from test_layout_drift import workbook
from test_validation import validate

HEADERS = [  # of the reported file
    *("Order Number", "Order Item ID", "SKU", "Partner SKU", "Product Name", "Category", "Order Date"),
    *("Statement Number", "Fulfillment Model", "Quantity", "Unit Price (AED)", "Gross Order Value (AED)"),
    *(
        "Seller Discount (AED)",
        "Customer Paid (AED)",
        "Order Status",
        "Return Date",
        "Estimated COGS (AED)",
        "Currency",
    ),
]
NAME, UNITS, UNIT, GROSS, DISCOUNT, PAID = 4, 9, 10, 11, 12, 13


def shares(total: str, count: int) -> list[D]:
    """An amount in `count` parts that add up to it exactly."""
    each, rest = divmod(int(D(total) * 100), count)
    return [D(each + (n < rest)) / 100 for n in range(count)]


def export() -> list[list[str]]:
    """Invented rows with the totals of the reported file: 1,000 rows, 1,161 units, 224,552.62 of unit prices."""
    prices = [(2, price) for price in shares("36933.20", 161)] + [(1, price) for price in shares("187619.42", 839)]
    rows = []
    for n, ((count, price), less) in enumerate(zip(prices, shares("8214.58", 1000), strict=True)):
        ids = [
            f"NAEB{n:06}",
            f"OI-{n}",
            f"N{n % 40:07}A",
            f"CUP-{n % 40}",
            "Cup",
            "Kitchen",
            f"2026-11-{n % 28 + 1:02}",
        ]
        money = [f"{amount:.2f}" for amount in (price, price * count, less, price * count - less)]
        rows.append([*ids, "STM-AE-2026-W45", "FBN", str(count), *money, "Delivered", "", "9.00", "AED"])
    return [HEADERS, *rows]


def without(rows, *columns):
    return [[cell for n, cell in enumerate(row) if n not in columns] for row in rows]


def found(owner_browser, rows) -> dict:
    _, _, shown = read(owner_browser, workbook({"Orders &amp; Prices": rows}), file_type="xlsx")
    assert (shown["report_type"], shown["held_for_review"]["rows"]) == ("noon_orders", 0)
    return shown["converted"]["orders"]


def test_line_total_is_not_the_unit_price(owner_browser, owner):
    rows = export()
    unit_prices = sum(D(row[UNIT]) for row in rows[1:])
    upload, _, shown = read(owner_browser, workbook({"Orders &amp; Prices": rows}), file_type="xlsx")
    orders = shown["converted"]["orders"]
    print(
        "\nPARSER", json.dumps({"rows": shown["rows"]["converted"], **orders, "sum_of_unit_prices": str(unit_prices)})
    )
    assert (shown["report_type"], shown["rows"]["converted"]) == ("noon_orders", 1000)
    assert orders["quantity"] == sum(int(row[UNITS]) for row in rows[1:]) == 1161
    assert (orders["item_price"], orders["discount"]) == ("261485.82", "8214.58")
    assert D(orders["item_price"]) != unit_prices == D("224552.62")
    assert D(orders["item_price"]) - D(orders["discount"]) == D("253271.24") == sum(D(row[PAID]) for row in rows[1:])

    done(save(owner_browser, upload, shown))
    saved = owner.execute(
        """select quantity, amount_inc_vat, discount_amount, marketplace_sku, other_sku from app.order_lines
           where order_ref = 'NAEB000000' and marketplace_account_id = %s""",
        [account_of(owner_browser)],
    ).fetchall()
    unit, less = D(rows[1][UNIT]), D(rows[1][DISCOUNT])
    assert saved == [(2, unit * 2, less, "CUP-0", "N0000000A")]


def test_a_unit_price_alone_is_multiplied(owner_browser):
    orders = found(owner_browser, without(export(), GROSS, PAID))
    assert (orders["item_price"], orders["discount"]) == ("261485.82", "8214.58")


def test_the_discount_is_not_taken_off_what_the_customer_paid(owner_browser):
    orders = found(owner_browser, without(export(), GROSS))
    assert (orders["item_price"], orders["discount"]) == ("253271.24", None)


def test_the_sellers_own_sku_next_to_noons(owner_browser, owner):
    rows = export()[:3]
    rows[0] = [{"SKU": "Noon SKU", "Partner SKU": "SKU"}.get(name, name) for name in rows[0]]
    upload, _, shown = read(owner_browser, workbook({"Orders &amp; Prices": rows}), file_type="xlsx")
    done(save(owner_browser, upload, shown))
    skus = owner.execute(
        "select marketplace_sku, other_sku from app.order_lines where marketplace_account_id = %s order by order_ref",
        [account_of(owner_browser)],
    ).fetchall()
    assert skus == [("CUP-0", "N0000000A"), ("CUP-1", "N0000001A")]


def test_a_remembered_match_of_the_unit_price_is_corrected(owner_browser, owner):
    """The match that a member made before this was fixed: Unit Price as the amount."""
    account = account_of(owner_browser)
    rows = export()[:4]
    first = inspected(owner_browser, workbook({"Orders &amp; Prices": rows}), file_type="xlsx")
    columns = {"1": "order_ref", "4": "marketplace_sku", "7": "posted_at", "10": "quantity", "11": "amount"}
    matched = by_hand(owner_browser, first, columns, "noon_orders")
    done(identify(owner_browser, first, account, **matched))
    done(map_columns(owner_browser, first))
    shown = done(validate(owner_browser, first))
    gross = str(sum(D(row[GROSS]) for row in rows[1:]))
    assert shown["converted"]["orders"]["item_price"] == gross, "multiplied"
    kept = owner.execute("select positions from app.column_mappings where marketplace_account_id = %s", [account])
    assert kept.fetchone()[0]["11"] == "amount"

    rows[1][NAME] = "Another cup"
    again = inspected(owner_browser, workbook({"Orders &amp; Prices": rows}), file_type="xlsx")
    read_as = done(identify(owner_browser, again, account))["files"][0]["sheets"][0]["columns"]
    assert {c["header"]: c["field"] for c in read_as}["Unit Price (AED)"] is None
    assert {c["header"]: c["field"] for c in read_as}["Gross Order Value (AED)"] == "amount"
