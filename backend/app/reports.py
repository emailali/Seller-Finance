"""The marketplace reports that this app knows: how to recognise one by its headers, and which columns it keeps.

A column that is not listed here is dropped, whatever it is called. That is what keeps buyer data out, so add a column
only if it can never hold a buyer's name, email, phone or address.

Two of the Noon layouts follow Noon's own help pages. All other headers come from a demo workbook of the product owner.
Before a real seller uses this, all of them must be checked against real exports (see docs/IMPLEMENTATION_TRACKER.md).
"""

import hashlib
import json
from dataclasses import dataclass, field
from typing import Literal, get_args

from app.inspect_worker import meaning, normal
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
)


@dataclass(frozen=True)
class Report:
    marketplace: Marketplace | None  # None if it can be of either
    title: str
    signature: frozenset[str]  # a sheet with a column for each of these fields is this report
    fields: dict[str, str]  # header to allowlisted field. Headers with the same field are other names for one column
    optional: frozenset[str] = frozenset()  # fields
    _by_meaning: dict[str, str] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        for header, name in self.fields.items():
            if self.fields[self._by_meaning.setdefault(meaning(header), header)] != name:
                raise ValueError(f"{header} is too similar to another column of the {self.title}")

    def known(self, header: str) -> str | None:
        """The name in `fields` for a header from a file, or None if the column is dropped."""
        name = normal(header)
        if name in self.fields:
            return name
        wanted = meaning(header)
        return self._by_meaning.get(wanted) or self._by_typo(wanted)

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

    def usual_header(self, field: str) -> str:
        return next(header for header, known in self.fields.items() if known == field)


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
            "item-price": "amount",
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
            **_any("posted_at", "order-date", "ordered-date", "order-timestamp", "ordered-on"),
            **_any("order_status", "status", "order-status", "item-status"),
            "quantity": "quantity",
            **_any("currency", "currency", "currency-code"),
            **_any("amount", "offer-price", "item-price", "selling-price", "price"),
            **_any("shipping_amount", "shipping-price", "shipping-charge"),
            **_any("item_discount", "seller-discount", "coupon-discount"),
        },
        optional=frozenset({"other_sku", "quantity", "shipping_amount", "item_discount"}),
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
}
assert set(REPORTS) == set(get_args(ReportType))
MARKETPLACES: dict[Marketplace, str] = {"amazon_ae": "Amazon.ae", "noon": "Noon"}
KNOWN_HEADERS = sorted({meaning(header) for report in REPORTS.values() for header in report.fields})


def recognise(headers: list[str]) -> ReportType | None:
    for kind, report in REPORTS.items():
        found = report.found(headers)
        if all(found[field] for field in report.signature):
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
