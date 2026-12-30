"""The marketplace reports that this app knows: how to recognise one by its headers, and which columns it keeps.

A column that is not listed here is dropped, whatever it is called. That is what keeps buyer data out, so add a column
only if it can never hold a buyer's name, email, phone or address.

Two of the Noon layouts follow Noon's own help pages. All other headers come from a demo workbook of the product owner.
Before a real seller uses this, all of them must be checked against real exports (see docs/IMPLEMENTATION_TRACKER.md).
"""

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal, get_args

from app.inspect_worker import meaning as meaning
from app.inspect_worker import normal as normal
from app.inspect_worker import words
from app.marketplace_accounts import Marketplace

ReportType = Literal[
    "amazon_ae_settlement_v2",
    "amazon_ae_all_orders",
    "noon_statement_detail",
    "noon_transactions",
    "noon_statement_report",
    "noon_payout_summary",
    "settlement_overview",
    "noon_orders",
    "amazon_fba_returns",
    "amazon_fba_reimbursements",
    "refund_log",
    "payout_schedule",
    "uae_fee_tax_invoice",
    "bank_statement",
    "noon_statement_of_account",
    "noon_fee_documents",
    "noon_stock_report",
    "product_costs",
]
# What the buyers ordered. It holds no statement.
ORDER_REPORTS: tuple[ReportType, ...] = ("amazon_ae_all_orders", "noon_orders")
# Lists next to the statements. They say where money is, and are never added to a net payout.
SIDE_REPORTS: tuple[ReportType, ...] = (
    "amazon_fba_returns",
    "amazon_fba_reimbursements",
    "refund_log",
    "payout_schedule",
    "uae_fee_tax_invoice",
    "bank_statement",
    "noon_statement_of_account",
    "noon_fee_documents",
    "noon_stock_report",
)
# What a unit costs the seller. No marketplace makes it, and it says nothing about a day or an order.
COST_LISTS: tuple[ReportType, ...] = ("product_costs",)


@dataclass(frozen=True)
class Report:
    marketplace: Marketplace | None  # None if it can be of either
    title: str
    signature: frozenset[str]  # a sheet with a column for each of these fields is this report. Empty if only layouts do
    fields: dict[str, str]  # header to allowlisted field. Headers with the same field are other names for one column
    optional: frozenset[str] = frozenset()  # fields
    # Sheets of this report that look different from each other. Each has the known headers that tell it, all of them.
    layouts: tuple[frozenset[str], ...] = ()
    _by_meaning: dict[str, str] = field(init=False, default_factory=dict)
    _in_one_word: dict[str, str] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        for header, name in self.fields.items():
            if self.fields[self._by_meaning.setdefault(meaning(header), header)] != name:
                raise ValueError(f"{header} is too similar to another column of the {self.title}")
            for word in _in_one_word(header):
                self._in_one_word.setdefault(word, header)

    def known(self, header: str) -> str | None:
        """The name in `fields` for a header from a file, or None if the column is dropped."""
        name = normal(header)
        if name in self.fields:
            return name
        wanted = meaning(header)
        return (
            self._by_meaning.get(wanted)
            or next((self._in_one_word[word] for word in _in_one_word(header) if word in self._in_one_word), None)
            or self._by_typo(wanted)
        )

    def _by_typo(self, wanted: str) -> str | None:
        """Forgives one wrong, missing, extra or swapped letter in a long header, if only one column is that close."""
        if len(wanted) < 8:
            return None
        near = [known for known in self._by_meaning if len(known) >= 8 and _is_one_typo(known, wanted)]
        return self._by_meaning[near[0]] if len({self.fields[self._by_meaning[known]] for known in near}) == 1 else None

    def found(self, headers: list[str]) -> dict[str, list[str]]:
        """Each field, with the known headers that hold it."""
        names = [name for header in headers if (name := self.known(header))]
        return {
            field: [name for name in names if self.fields[name] == field]
            for field in dict.fromkeys(self.fields.values())
        }

    def is_layout(self, headers: list[str]) -> bool:
        names = {self.known(header) for header in headers}
        return any(layout <= names for layout in self.layouts)

    def is_found_in(self, headers: list[str]) -> bool:
        found = self.found(headers)
        return bool(self.signature) and all(found[field] for field in self.signature) or self.is_layout(headers)

    def usual_header(self, field: str) -> str:
        return next(header for header, known in self.fields.items() if known == field)


def _in_one_word(header: str) -> tuple[str, str]:
    """For "orderid" and "penaltiesadj": with and without what `meaning` changes."""
    word = re.sub(r"[\W_]+", "", header.casefold())
    return meaning(header).replace("-", "").removesuffix("aed"), word.removesuffix("aed") or word


def _is_one_typo(one: str, other: str) -> bool:
    if abs(len(one) - len(other)) > 1 or one == other:
        return False
    start = next((i for i, (a, b) in enumerate(zip(one, other, strict=False)) if a != b), min(len(one), len(other)))
    a, b = one[start:], other[start:]
    if any(sign.isdigit() or sign == "-" for sign in a[:1] + b[:1]):  # "fee 1" and "fee 2" are two columns
        return False
    return a[1:] == b[1:] or a[1:] == b or a == b[1:] or (a[:2] == b[1::-1] and a[2:] == b[2:] and len(a) > 1)


def _any(field: str, *headers: str) -> dict[str, str]:
    return dict.fromkeys(headers, field)


def _fee(field: str, *headers: str) -> dict[str, str]:
    """Real Noon exports can say "including VAT". The stored mapping keeps the name found, so Validate can tell."""
    return _any(field, *headers, *(f"{header}-including-vat" for header in headers))


_PARTNER_SKU = _any("marketplace_sku", "partner-sku", "partner-skus", "partner-skus/skus")

# What an orders report can call the money of a row, the best first. Only one of them is read (see `_one_amount`).
_ORDER_TOTALS = ("gross-order-value", "gross-order-amount", "gross-value", "order-value", "line-total", "gross-amount")
AFTER_DISCOUNT = ("customer-paid", "customer-paid-amount", "amount-paid-by-customer", "paid-by-customer", "buyer-paid")
UNIT_PRICES = ("unit-price", "price-per-unit", "unit-selling-price", "price-per-item", "item-unit-price")

# What a cost list can call the full cost of one unit, the best first. The cost of one part, such as freight, is none.
_UNIT_COSTS = (
    *(
        "landed-unit-cost",
        "landed-cost",
        "landed-unit-cost-(aed,-excl.-vat)",
        "landed-cost-per-unit",
        "total-unit-cost",
    ),
    *("unit-cost", "cost-per-unit", "cost-of-goods", "cogs", "cost-price", "product-cost", "item-cost", "cost"),
    *("purchase-price", "purchase-cost", "supplier-cost"),
)
# inspect_worker.py gives this name to the first column of a balance, whose rows are "Opening Balance" and so on
BALANCE_LINE = "balance-line"

REPORTS: dict[ReportType, Report] = {
    "amazon_ae_settlement_v2": Report(
        marketplace="amazon_ae",
        title="Amazon.ae settlement report (V2)",
        signature=frozenset({"statement_ref", "amount_type", "fee_name", "amount"}),
        fields={
            "settlement-id": "statement_ref",
            "settlement-start-date": "period_start",
            "settlement-end-date": "period_end",
            "deposit-date": "paid_on",
            "total-amount": "payout_amount",
            "currency": "currency",
            "transaction-type": "line_type",
            "order-id": "order_ref",
            "amount-type": "amount_type",
            "amount-description": "fee_name",
            "amount": "amount",
            "posted-date": "posted_on",
            "posted-date-time": "posted_at",
            "sku": "marketplace_sku",
            "quantity-purchased": "quantity",
            "marketplace-name": "marketplace_name",  # a row of another marketplace is held
            # Not Amazon's, and never added up. If a file has both, a row in which they disagree is held.
            **_fee("fee_referral", "referral-fee"),
        },
        optional=frozenset({"posted_at", "posted_on", "payout_amount", "marketplace_name", "fee_referral"}),
    ),
    "amazon_ae_all_orders": Report(
        marketplace="amazon_ae",
        title="Amazon.ae all orders report",
        signature=frozenset({"order_ref", "posted_at", "amount"}),
        fields={
            "amazon-order-id": "order_ref",
            "purchase-date": "posted_at",
            "order-status": "order_status",
            "sku": "marketplace_sku",
            "asin": "other_sku",
            "quantity": "quantity",
            "currency": "currency",
            **_any("amount", "item-price", *UNIT_PRICES),
            "item-tax": "vat_amount",
            "shipping-price": "shipping_amount",
            "gift-wrap-price": "gift_wrap_amount",
            "item-promotion-discount": "item_discount",
            "ship-promotion-discount": "shipping_discount",
        },
        optional=frozenset({"other_sku", "shipping_amount", "gift_wrap_amount", "item_discount", "shipping_discount"}),
    ),
    # https://helpcenter.noon.partners/en/category/finance-and-payments/new-statement-detail-report
    # Its fees are without VAT. The VAT has lines of its own.
    "noon_statement_detail": Report(
        marketplace="noon",
        title="Noon statement detail report",
        signature=frozenset({"statement_ref", "fee_name", "sale_amount", "net_amount"}),
        fields={
            "statement-nr": "statement_ref",
            "statement-date": "statement_date",
            "order-nr": "order_ref",
            "item-nr": "item_ref",
            **_any("transaction_ref", "reference-number", "reference-nr"),
            **_PARTNER_SKU,
            **_any("other_sku", "sku", "noon-sku"),  # for a row without the seller's own code
            **_any("awb_ref", "awb-nr", "awb"),  # some fees are for a shipment, and name no product
            "id-partner": "partner_ref",
            "shipped-date": "shipped_on",
            "fee-name": "fee_name",
            "item-status": "order_status",
            "ordered-date": "ordered_on",
            "delivered-date": "delivered_on",
            "returned-date": "returned_on",
            "currency-code": "currency",
            "net-proceeds": "sale_amount",
            "referral-fee": "fee_referral",
            "fbn-outbound-fee": "fee_fulfilment",
            "noon-markup": "price_adjustment",
            "noon-promo": "order_subsidy",
            "shipping-fee": "shipping_credit",  # Noon pays back what the customer paid for shipping
            "other-amounts": "other_amount",
            "total-payment": "net_amount",
        },
        optional=frozenset({"other_sku", "awb_ref", "partner_ref", "shipped_on"}),
    ),
    # https://helpcenter.noon.partners/en/category/finance-and-payments/understanding-the-transaction-view
    # The other names were noted by the product owner. Payouts and balance transfers are rows of this report too.
    "noon_transactions": Report(
        marketplace="noon",
        title="Noon transactions export",
        signature=frozenset({"transaction_ref", "sale_amount", "fee_referral", "net_amount"}),
        fields={
            **_any("transaction_ref", "reference-number", "reference-nr"),
            **_any("order_ref", "order-number", "order-nr"),
            **_any("item_ref", "item-number", "item-nr"),
            "order-date": "ordered_on",
            "transaction-date": "posted_on",
            "title": "fee_name",  # a product, a fee or a payout, depending on the row
            **_PARTNER_SKU,
            "transaction-type": "line_type",
            "currency": "currency",
            "net-proceeds": "sale_amount",
            **_fee("fee_referral", "referral-fee", "referral-fees"),
            **_fee(
                "fee_fulfilment",
                "fulfillment-&-logistic-fee",
                "fullfilment-&-logistics-fees",
            ),
            **_any("shipping_credit", "shipping-credits", "shipping-credits/subsidies"),
            **_fee("other_order_fee", "other-order-fee", "other-order-fees"),
            "order-subsidies": "order_subsidy",
            **_fee("non_order_fee", "non-order-fee", "non-order-fees"),
            **_any("non_order_subsidy", "non-order-subsidy", "non-order-subsidies"),
            **_fee("other_amount", "others"),
            "total": "net_amount",
        },
        # Validate notices a dropped amount, because each row must add up to its total.
        optional=frozenset(
            {"item_ref", "ordered_on", "fee_name", "other_order_fee", "order_subsidy", "non_order_subsidy"}
        ),
    ),
    "noon_statement_report": Report(
        marketplace="noon",
        title="Noon statement report (demo layout)",
        signature=frozenset({"order_ref", "sale_amount", "fee_referral", "net_amount"}),
        fields={
            "statement-id": "statement_ref",
            "statement-date": "statement_date",
            "invoice-date": "posted_on",
            **_any("order_ref", "order-nr", "order-id"),
            **_any("item_ref", "item-nr", "item"),
            **_PARTNER_SKU,
            "transaction-type": "line_type",
            "currency": "currency",
            "quantity": "quantity",
            **_any("sale_amount", "gross-sales-(aed)", "item-price-(gross)"),
            "noon-commission-(aed)": "fee_referral",
            **_any("fee_fulfilment", "fbn-fulfillment-fee-(aed)", "fbn-/-shipping", "fbn-/-shipping-fee"),
            "shipping-/-directship-fee-(aed)": "fee_shipping",
            "payment-/-cod-fee-(aed)": "fee_payment",
            **_any("fee_adjustment", "penalties-/-adjustments-(aed)", "penalties-/-adj"),
            **_any("fee_vat", "vat-on-fees-5%-(aed)", "vat-on-fees-(aed)"),
            "net-payable-(aed)": "net_amount",
            **_any("payout_ref", "payout-id", "payout-batch-id", "payout-batch"),
        },
        # A row needs one date. Each row must add up to its total, so a missing amount is noticed.
        optional=frozenset(
            {"statement_ref", "statement_date", "posted_on", "item_ref", "quantity", "fee_shipping", "fee_payment"}
        ),
    ),
    "noon_payout_summary": Report(
        marketplace="noon",
        title="Noon payout summary (demo layout)",
        signature=frozenset({"payout_ref", "paid_on", "payout_amount"}),
        fields={
            "payout-id": "payout_ref",
            "period-start": "period_start",
            "period-end": "period_end",
            "payout-date": "paid_on",
            "currency": "currency",
            "total-sales-(aed)": "sale_amount",
            "total-returns-(aed)": "refund_amount",
            "total-commissions-(aed)": "fee_referral",
            "total-fulfillment/shipping-(aed)": "fee_fulfilment",
            "total-vat-on-fees-(aed)": "fee_vat",
            "reserve-/-hold-(aed)": "reserve_amount",
            "net-payout-amount-(aed)": "payout_amount",
            "payout-status": "payout_status",
        },
        optional=frozenset({"payout_status"}),
    ),
    # One row for each settlement, as sellers and accounting templates keep them. Not made by a marketplace, so it
    # never counts next to a report that is (see analytics.py).
    "settlement_overview": Report(
        marketplace=None,
        title="Settlement overview (one row for each settlement)",
        signature=frozenset({"statement_ref", "sale_amount", "net_amount"}),
        fields={
            "settlement-id": "statement_ref",
            "settlement-date": "statement_date",
            **_any("period_start", "period-start", "settlement-start-date"),
            **_any("period_end", "period-end", "settlement-end-date"),
            "deposit-date": "paid_on",
            "currency": "currency",
            **_any("sale_amount", "gross", "gross-sales", "product-sales"),
            "shipping-credits": "shipping_credit",
            "promotional-rebates": "promotion_amount",
            "refunds": "refund_amount",
            **_any("fee_total", "fees", "total-fees"),
            "referral-fees": "fee_referral",
            "fba-fulfillment-fees": "fee_fulfilment",
            "fba-storage-fees": "fee_storage",
            "advertising-ppc": "fee_advertising",
            "reimbursements": "reimbursement",
            "reserve-held-or-released": "reserve_amount",
            "other-adjustments": "fee_adjustment",
            **_any("net_amount", "net-amount", "net-payout", "net-bank-deposit"),
        },
        optional=frozenset(
            {"statement_date", "period_start", "period_end", "paid_on", "currency", "shipping_credit"}
            | {"promotion_amount", "fee_total", "fee_referral", "fee_fulfilment", "fee_storage", "fee_advertising"}
            | {"reimbursement", "reserve_amount", "fee_adjustment"}
        ),
    ),
    # Noon has an export of its orders, and does not publish the headers. These are the names in its other reports.
    "noon_orders": Report(
        marketplace="noon",
        title="Noon orders export (layout not confirmed)",
        signature=frozenset({"order_ref", "posted_at", "order_status", "marketplace_sku", "amount"}),
        fields={
            **_any("order_ref", "order-nr", "order-number", "order-id"),
            **_PARTNER_SKU,
            **_any("other_sku", "noon-sku", "sku"),
            **_any("posted_at", "order-date", "ordered-date", "order-timestamp", "ordered-on", "order-placed-at"),
            **_any("item_ref", "item-nr", "item-number", "order-item-id"),
            **_any("awb_ref", "awb-nr", "awb"),
            **_any("delivered_on", "delivered-at", "delivered-date"),
            "id-partner": "partner_ref",
            **_any("order_status", "status", "order-status", "item-status"),
            "quantity": "quantity",
            **_any("currency", "currency", "currency-code"),
            **_any("amount", *_ORDER_TOTALS, *AFTER_DISCOUNT),
            **_any("amount", "offer-price", "item-price", "selling-price", "price", *UNIT_PRICES),
            **_any("shipping_amount", "shipping-price", "shipping-charge"),
            **_any("item_discount", "seller-discount", "coupon-discount"),
        },
        optional=frozenset({"other_sku", "quantity", "shipping_amount", "item_discount"})
        | {"item_ref", "awb_ref", "delivered_on", "partner_ref"},
        # One export has a row for each item, and no amounts. Its names are from a third-party list of fields.
        layouts=(frozenset({"order-nr", "item-nr", "item-status", "order-placed-at"}),),
    ),
    # The next two are lists that sellers and tools keep, with the usual names of their columns. The log comes before
    # Amazon's returns report, which has no amounts.
    "refund_log": Report(
        marketplace=None,
        title="Refund and adjustment log",
        signature=frozenset({"order_ref", "amount", "record_status"}),
        fields={
            **_any("record_ref", "refund-id", "return-id", "adjustment-id", "claim-id", "case-id", "rma-id"),
            **_any("order_ref", "order-id", "order-nr", "order-number", "amazon-order-id"),
            **_any("marketplace_sku", "sku", "partner-sku", "seller-sku", "merchant-sku"),
            **_any("other_sku", "asin", "noon-sku"),
            **_any("happened_on", "refund-date", "request-date", "requested-date", "return-date", "adjustment-date"),
            **_any("happened_on", "return-request-date", "created-date", "claim-date"),
            **_any("record_status", "refund-status", "return-status", "adjustment-status", "claim-status", "status"),
            **_any("record_kind", "type", "refund-type", "adjustment-type"),
            **_any("reason", "reason", "refund-reason", "return-reason", "adjustment-reason"),
            **_any("amount", "refund-amount", "refunded-amount", "adjustment-amount", "claim-amount"),
            **_any("quantity", "quantity", "return-quantity"),
            **_any("currency", "currency", "currency-code"),
        },
        optional=frozenset({"record_ref", "other_sku", "record_kind", "reason", "quantity"}),
    ),
    "payout_schedule": Report(
        marketplace=None,
        title="Reserve and payout schedule",
        signature=frozenset({"happened_on", "record_status", "amount"}),
        fields={
            **_any("statement_ref", "settlement-id", "statement-id", "statement-nr"),
            **_any("record_ref", "payout-id", "payout-ref", "transfer-id", "reserve-id"),
            **_any("happened_on", "scheduled-date", "scheduled-payout-date", "expected-date", "expected-payout-date"),
            **_any("happened_on", "release-date", "expected-release-date", "scheduled-release-date"),
            **_any("record_kind", "type", "entry-type", "schedule-type"),
            **_any("record_status", "status", "payout-status", "reserve-status"),
            **_any("reason", "reason", "reserve-reason"),
            **_any("amount", "amount", "scheduled-amount", "expected-amount", "payout-amount", "reserve-amount"),
            **_any("currency", "currency", "currency-code"),
        },
        optional=frozenset({"statement_ref", "record_ref", "reason"}),
    ),
    # https://developer-docs.amazon.com/sp-api/docs/report-type-values-fba
    # Items that came back. It has no amounts, and the comments of customers are dropped.
    "amazon_fba_returns": Report(
        marketplace="amazon_ae",
        title="Amazon FBA customer returns report",
        signature=frozenset({"order_ref", "happened_on", "marketplace_sku", "reason"}),
        fields={
            "return-date": "happened_on",
            **_any("order_ref", "order-id", "amazon-order-id"),
            "sku": "marketplace_sku",
            "asin": "other_sku",
            "quantity": "quantity",
            "detailed-disposition": "record_kind",
            "reason": "reason",
            "status": "record_status",
            **_any("record_ref", "license-plate-number", "lpn"),
        },
        optional=frozenset({"other_sku", "record_kind", "record_status", "record_ref"}),
    ),
    "amazon_fba_reimbursements": Report(
        marketplace="amazon_ae",
        title="Amazon FBA reimbursements report",
        signature=frozenset({"record_ref", "happened_on", "amount"}),
        fields={
            "approval-date": "happened_on",
            "reimbursement-id": "record_ref",
            "amazon-order-id": "order_ref",
            "reason": "reason",
            "sku": "marketplace_sku",
            "asin": "other_sku",
            "currency-unit": "currency",
            "amount-total": "amount",
            "quantity-reimbursed-total": "quantity",
        },
        optional=frozenset({"order_ref", "other_sku", "quantity"}),
    ),
    # The names and tax numbers on it are dropped.
    "uae_fee_tax_invoice": Report(
        marketplace=None,
        title="UAE fee tax invoice (demo layout)",
        signature=frozenset({"record_ref", "happened_on", "amount", "vat_amount"}),
        fields={
            "document-type": "record_kind",
            **_any("record_ref", "invoice-number", "tax-invoice-number"),
            "invoice-date": "happened_on",
            "supply-period-start": "period_start",
            "supply-period-end": "period_end",
            **_any("reason", "service-/-fee-description", "description"),
            **_any("amount_ex_vat", "net-amount-(aed)", "net-amount-(excl.-vat)"),
            "vat-amount-(aed)": "vat_amount",
            **_any("amount", "gross-amount-(incl.-vat)", "gross-amount-(aed)", "total-amount-(incl.-vat)"),
            "currency": "currency",
        },
        optional=frozenset({"record_kind", "period_start", "period_end", "reason"}),
    ),
    # Money in, by day. The text of the bank is dropped, because it can name a person.
    "bank_statement": Report(
        marketplace=None,
        title="Bank statement",
        signature=frozenset({"happened_on", "credit_amount"}),
        fields={
            **_any("happened_on", "transaction-date", "value-date", "posting-date", "booking-date"),
            **_any("record_ref", "bank-transaction-id", "transaction-id", "reference-number", "reference"),
            **_any("record_ref", "transaction-reference", "bank-reference"),
            **_any("credit_amount", "credit-amount-(money-in)", "credit", "credit-amount", "money-in", "paid-in"),
            **_any("debit_amount", "debit-amount-(money-out)", "debit", "debit-amount", "money-out", "paid-out"),
            "amount": "amount",
            **_any("currency", "currency", "currency-code"),
        },
        optional=frozenset({"record_ref", "debit_amount", "amount"}),
    ),
    # The month in several sheets: the total of each statement, the payouts, and the balance. It repeats money that the
    # statements hold line by line, so it only checks them. Sheet names and layouts are not confirmed.
    "noon_statement_of_account": Report(
        marketplace="noon",
        title="Noon statement of account (layout not confirmed)",
        signature=frozenset(),
        fields={
            **_any("record_ref", "reference-number", "bank-transaction-id"),
            **_any("happened_on", "date", "initiation-date"),
            "transaction-type": "record_kind",
            "statement-number": "statement_ref",
            "net-proceeds": "sale_amount",
            "fees": "fee_total",
            **_any("amount", "total", "transferred-amount"),
            BALANCE_LINE: "fee_name",
        },
        layouts=(
            frozenset({"reference-number", "transaction-type", "net-proceeds", "fees", "total"}),
            frozenset({"statement-number", "initiation-date", "transferred-amount", "bank-transaction-id"}),
            frozenset({BALANCE_LINE, "total"}),
        ),
    ),
    # A list of the documents, and the lines of each. The lines count if the file has them.
    "noon_fee_documents": Report(
        marketplace="noon",
        title="Noon fee invoices and credit notes (layout not confirmed)",
        signature=frozenset(),
        fields={
            **_any("record_ref", "document", "document-number"),
            "document-type": "record_kind",
            **_any("statement_ref", "transaction", "statement-number"),
            **_any("happened_on", "date", "statement-date"),
            "description": "reason",
            "e-invoicing-status": "record_status",
            **_any("amount_ex_vat", "amount-excl.-vat", "amount-excluding-vat"),
            "vat-amount": "vat_amount",
            **_any("amount", "total-amount", "total-incl.-vat"),
        },
        layouts=(
            frozenset({"document", "transaction", "total-amount", "e-invoicing-status"}),
            frozenset({"document-number", "document-type", "statement-number", "vat-amount", "total-incl.-vat"}),
        ),
    ),
    # What Noon paid for lost and damaged stock, and the units that it counted.
    "noon_stock_report": Report(
        marketplace="noon",
        title="Noon stock reconciliation (layout not confirmed)",
        signature=frozenset(),
        fields={
            "statement-number": "statement_ref",
            "reference-number": "record_ref",
            "fee-type": "reason",
            **_PARTNER_SKU,
            **_any("other_sku", "sku", "noon-sku"),
            **_any("barcode", "pbarcode", "p-barcode"),
            "recon-month": "period_month",
            "quantity": "quantity",
            "amount": "amount",
            "currency": "currency",
            "id-partner": "partner_ref",
            "warehouse-code": "record_kind",
            "opening-stock": "units_opening",
            "lost-and-found": "units_lost",
            "closing-stock": "units_closing",
        },
        layouts=(
            frozenset({"opening-stock", "lost-and-found", "closing-stock"}),
            frozenset({"statement-number", "reference-number", "fee-type", "recon-month", "amount"}),
        ),
    ),
    # The last one, because a sheet with a date or an order is something else (see `is_cost_list`).
    "product_costs": Report(
        marketplace=None,
        title="Product costs",
        signature=frozenset({"unit_cost"}),
        fields={
            **_any("marketplace_sku", "seller-sku", "partner-sku", "merchant-sku", "msku", "sku"),
            **_any("other_sku", "noon-sku", "asin"),
            **_any("barcode", "barcode", "ean", "pbarcode"),
            **_any("unit_cost", *_UNIT_COSTS),
            **_any("currency", "currency", "currency-code"),
        },
        optional=frozenset({"marketplace_sku", "other_sku", "barcode", "currency"}),
    ),
}
assert set(REPORTS) == set(get_args(ReportType))
MARKETPLACES: dict[Marketplace, str] = {"amazon_ae": "Amazon.ae", "noon": "Noon"}

# Other names for a column that sellers, tools and new versions of a report use. They count only if a sheet has no
# column with a name from the lists above, so they never change how a known layout is read.
_DATES = (
    "date",
    "posting-date",
    "transaction-date",
    "posted-on",
    "created-at",
    "date-time",
    "txn-date",
    "trx-date",
) + (
    "date-of-transaction",
    "entry-date",
)
OTHER_NAMES: dict[str, tuple[str, ...]] = {
    "statement_ref": ("settlement", "settlement-number", "settlement-ref", "statement", "statement-id", "statement-no")
    + ("statement-number", "statement-reference", "statement-nr", "settlement-id", "report-id"),
    "payout_ref": ("payout", "payout-number", "payout-reference", "payout-nr", "transfer-id", "batch-id"),
    "period_start": ("start-date", "from", "from-date", "date-from", "period-from", "statement-start-date"),
    "period_end": ("end-date", "to", "to-date", "date-to", "period-to", "statement-end-date"),
    "paid_on": ("payment-date", "paid-on", "transfer-date", "payout-date", "deposit-date", "paid-date"),
    "statement_date": ("statement-date", "settlement-date", "date"),
    "currency": ("currency", "currency-code", "ccy", "curr", "currency-unit"),
    "order_ref": ("order", "order-id", "order-nr", "order-number", "order-ref", "order-reference", "amazon-order-id")
    + ("marketplace-order-id", "noon-order-id", "noon-order-nr"),
    "marketplace_sku": ("sku", "seller-sku", "merchant-sku", "msku", "partner-sku", "psku", "product-sku", "item-sku"),
    "other_sku": ("asin", "noon-sku", "zsku", "product-id"),
    "line_type": ("type", "transaction-type", "transaction", "entry-type", "trans-type", "event-type")
    + ("type-of-transaction", "txn-type", "trx-type"),
    "amount_type": ("amount-type", "category", "amount-category", "charge-type"),
    "fee_name": ("description", "amount-description", "fee-name", "fee-type", "fee", "fee-description", "details"),
    "posted_on": _DATES,
    "posted_at": ("order-date", "purchase-date", "ordered-at", "order-created-at", "order-time", *_DATES),
    "happened_on": ("status-date", "refunded-on", "returned-on", "invoice-date", *_DATES),
    "quantity": ("qty", "quantity", "units", "quantity-ordered", "quantity-purchased"),
    "order_status": ("status", "order-status", "item-status", "order-state", "fulfillment-status"),
    "amount": ("amount", "total", "value", "net-amount", "item-price", "price", "selling-price", "total-price")
    + ("item-total", "order-total", "sales-price"),
    "vat_amount": ("vat", "vat-amount", "tax", "tax-amount", "item-tax", "vat-5%"),
    "amount_ex_vat": ("net", "net-amount", "amount-excluding-vat", "amount-excl-vat", "subtotal", "taxable-amount"),
    "sale_amount": ("sales", "gross", "gross-sales", "item-price", "sale-price", "gross-amount", "product-sales")
    + ("offer-price", "net-proceeds", "selling-price", "sale-amount", "price"),
    "fee_referral": ("commission", "commissions", "referral", "referral-fee", "noon-commission", "commission-fee")
    + ("marketplace-commission", "marketplace-fee"),
    "fee_fulfilment": ("fulfillment", "fulfillment-fee", "fbn-fee", "fbn-fees", "fbn-fulfillment-fee", "fba-fee")
    + ("fba-fees", "logistics-fee", "logistics-fees", "fulfillment-&-logistics-fee", "fbn-outbound-fee"),
    "fee_shipping": ("shipping-fee", "delivery-fee", "directship-fee", "shipping"),
    "fee_payment": ("payment-fee", "cod-fee", "payment-processing-fee"),
    "fee_storage": ("storage", "storage-fee", "storage-fees"),
    "fee_advertising": ("advertising", "ads", "ad-spend", "advertising-fee", "advertising-fees"),
    "fee_vat": ("vat-on-fees", "fee-vat", "vat", "vat-5%", "vat-amount", "fees-vat")
    + ("vat-on-commission", "vat-on-commissions", "vat-on-fee", "vat-on-noon-fees", "vat-on-referral-fee"),
    "fee_adjustment": ("adjustment", "adjustments", "penalty", "penalties"),
    "refund_amount": ("refund", "refunds", "returns", "refund-amount", "refunded-amount"),
    "net_amount": ("net", "net-amount", "net-payable", "net-payout", "net-total", "total", "total-payment", "payable")
    + ("payout", "payout-amount", "amount-payable", "net-settlement", "final-payout"),
    "payout_amount": ("payout", "payout-amount", "net-payout", "net-payout-amount", "amount-paid", "total-amount")
    + ("transfer-amount", "deposit-amount", "deposit-total"),
    "reserve_amount": ("reserve", "reserve-amount", "hold", "on-hold", "reserve-held"),
    "record_ref": ("reference", "ref", "invoice-no", "invoice-number", "tax-invoice-no", "case-id", "refund-id"),
    "record_status": ("status", "state", "refund-status", "payout-status"),
    "record_kind": ("type", "kind", "document-type"),
    "reason": ("reason", "comment", "description"),
    "credit_amount": ("credit", "credits", "deposit", "deposits", "money-in", "credit-aed", "amount-credited"),
    "awb_ref": ("awb", "awb-number", "airway-bill", "tracking-number"),
    "debit_amount": ("debit", "debits", "withdrawal", "withdrawals", "money-out", "debit-aed"),
}
KNOWN_HEADERS = sorted(
    {meaning(header) for report in REPORTS.values() for header in report.fields}
    | {meaning(name) for names in OTHER_NAMES.values() for name in names}
    | {meaning(word) for report in REPORTS.values() for header in report.fields for word in _in_one_word(header)}
)

# What a sheet must have to be read as this report: one column of each group. Everything else can be missing, and the
# checks that need it then say so.
NEEDED: dict[ReportType, tuple[tuple[str, ...], ...]] = {
    "amazon_ae_settlement_v2": (("amount",), ("fee_name", "amount_type", "line_type")),
    "amazon_ae_all_orders": (("order_ref",), ("posted_at",), ("amount",)),
    "noon_statement_detail": (("net_amount", "sale_amount"), ("fee_name",)),
    "noon_transactions": (("net_amount", "sale_amount"), ("line_type", "transaction_ref", "order_ref")),
    "noon_statement_report": (("net_amount", "sale_amount"), ("order_ref", "statement_ref", "line_type")),
    "noon_payout_summary": (("payout_amount",), ("payout_ref", "paid_on")),
    "settlement_overview": (("net_amount",), ("statement_ref", "statement_date", "period_end", "paid_on")),
    "noon_orders": (("order_ref",), ("posted_at",), ("amount", "item_ref")),
    "amazon_fba_returns": (("order_ref",), ("happened_on",)),
    "amazon_fba_reimbursements": (("happened_on",), ("amount",)),
    "refund_log": (("happened_on",), ("amount", "record_status"), ("order_ref", "record_ref")),
    "payout_schedule": (("happened_on",), ("amount",)),
    "uae_fee_tax_invoice": (("happened_on",), ("amount",)),
    "bank_statement": (("happened_on",), ("credit_amount", "amount")),
    "noon_statement_of_account": (("amount",), ("record_ref", "statement_ref", "fee_name")),
    "noon_fee_documents": (("record_ref",), ("happened_on",), ("amount",)),
    "noon_stock_report": (("amount", "units_lost"), ("record_ref", "barcode")),
    "product_costs": (("marketplace_sku", "other_sku"), ("unit_cost",)),
}
assert set(NEEDED) == set(REPORTS)


# Without one of these, the parts of a row need not add up to its total, and that is no fault of the row.
_NOON_AMOUNTS = ("sale_amount", "net_amount", "fee_referral", "fee_fulfilment", "fee_vat")
MAIN_AMOUNTS: dict[ReportType, tuple[str, ...]] = {
    "noon_transactions": tuple(field for field in _NOON_AMOUNTS if field in REPORTS["noon_transactions"].signature),
    "noon_statement_report": _NOON_AMOUNTS,
}


def has_needed(kind: ReportType, fields: Iterable[str]) -> bool:
    present = set(fields)
    return all(present.intersection(group) for group in NEEDED[kind])


def name_columns(kind: ReportType, headers: list[str]) -> list[str]:
    """For each column the known header that it stands for, or nothing if it is dropped. A name from OTHER_NAMES is used
    only for a field that no other column holds, and by one column only."""
    report = REPORTS[kind]
    names = [report.known(header) or "" for header in headers]
    unit_prices = {}
    if kind in COST_LISTS:
        _keep_the_best(report, names, "unit_cost")
    if kind == "bank_statement":  # the day of the transaction, and not the day that counts for interest
        _keep_the_best(report, names, "happened_on")
    if kind in ORDER_REPORTS:
        _one_amount(report, names)
        unit_prices = {i: name for i, name in enumerate(names) if name in UNIT_PRICES}
        names = ["" if name in UNIT_PRICES else name for name in names]
    held = {report.fields[name] for name in names if name}
    for field_, others in OTHER_NAMES.items():
        if field_ in held or field_ not in report.fields.values():
            continue
        wanted: dict[str, int] = {}
        for rank, other in enumerate(others):
            for word in (meaning(other), *_in_one_word(other)):
                wanted.setdefault(word, rank)
        free = [(min(ranks), i) for i, header in enumerate(headers) if not names[i]
                if (ranks := [wanted[w] for w in (meaning(header), *_in_one_word(header)) if w in wanted])]  # fmt: skip
        if free:
            names[min(free)[1]] = report.usual_header(field_)
            held.add(field_)
    if "amount" not in held:  # no column has the money of the whole row
        for i, name in unit_prices.items():
            names[i] = name
    return names


def _one_amount(report: Report, names: list[str]) -> None:
    """Keeps the best of several columns with money. An export can have the price of one unit, the value of all units
    and what the customer paid next to each other."""
    _keep_the_best(report, names, "amount")
    if "marketplace_sku" not in (held := {report.fields[name] for name in names if name}) and "other_sku" in held:
        if "sku" in names and "noon-sku" in names:  # then the plain one is the seller's own
            names[names.index("sku")] = report.usual_header("marketplace_sku")


def _keep_the_best(report: Report, names: list[str], field: str) -> None:
    order = list(report.fields)
    found = [i for i, name in enumerate(names) if name and report.fields[name] == field]
    for i in sorted(found, key=lambda i: order.index(names[i]))[1:]:
        names[i] = ""


def is_cost_list(headers: list[str]) -> bool:
    """A product code and a cost for one unit. With a date, an order or a statement, it is a list of something else."""
    others = {"date", "order", "statement", "invoice", "settlement", "payout", "quantity", "qty"}
    return not any(others.intersection(words(header)) for header in headers) and has_needed(
        "product_costs",
        {REPORTS["product_costs"].fields[name] for name in name_columns("product_costs", headers) if name},
    )


def best_guess(headers: list[str], marketplace: Marketplace | None) -> tuple[ReportType | None, bool]:
    """The report that fits a sheet with unusual names best, and whether it fits well enough to read it. One that fits
    less well only fills in the form in which a person matches the columns."""
    best: tuple[tuple[bool, int, int], ReportType] | None = None
    for place, (kind, report) in enumerate(REPORTS.items()):
        if report.marketplace and marketplace and report.marketplace != marketplace:
            continue
        if not report.signature or (kind in COST_LISTS and not is_cost_list(headers)):
            continue
        fields = {report.fields[name] for name in name_columns(kind, headers) if name}
        lacking = len(report.signature - fields)
        # Lists have few and common names, so all of their usual columns must be there.
        fits = has_needed(kind, fields) and (not lacking or (kind not in SIDE_REPORTS and lacking == 1))
        score = (fits and len(fields) >= 3, len(fields) - 2 * lacking, -place)
        if len(fields) >= 2 and (best is None or score > best[0]):
            best = score, kind
    return (best[1], best[0][0]) if best else (None, False)


def recognise(headers: list[str]) -> ReportType | None:
    for kind, report in REPORTS.items():
        if report.is_found_in(headers) and (kind not in COST_LISTS or is_cost_list(headers)):
            return kind
    return None


def states_currency(kind: ReportType, headers: list[str]) -> bool:
    """True also for a report that has no amounts."""
    return bool(REPORTS[kind].found(headers).get("currency", True))


def field_of(kind: ReportType, header: str) -> str | None:
    """None means that the column is dropped."""
    report = REPORTS[kind]
    known = report.known(header)
    return report.fields[known] if known else None


def missing(kind: ReportType, headers: list[str]) -> list[str]:
    """Shown to the person. The rows are still read, and those that need the column are held for review."""
    report = REPORTS[kind]
    if report.is_layout(headers):  # another sheet or export of this report has the others
        return []
    return [
        report.usual_header(field)
        for field, names in report.found(headers).items()
        if not names and field not in report.optional
    ]


def repeated(kind: ReportType, headers: list[str]) -> list[str]:
    """Columns that are kept and appear twice, also under another name. A row with two different values is held."""
    return [" / ".join(dict.fromkeys(names)) for names in REPORTS[kind].found(headers).values() if len(names) > 1]


def mapping(kind: ReportType, headers: list[str]) -> dict[str, str]:
    """What is stored. It has the names from the list above only, never a name that came from a file."""
    present = {REPORTS[kind].known(header) for header in headers}
    return {header: field for header, field in REPORTS[kind].fields.items() if header in present}


def fingerprint(headers: list[str]) -> str:
    """Tells one layout of a report from another without keeping its headers."""
    return hashlib.sha256(json.dumps([normal(header) for header in headers]).encode()).hexdigest()
