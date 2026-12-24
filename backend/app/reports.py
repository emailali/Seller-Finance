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
]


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
        return name if name in self.fields else self._by_meaning.get(meaning(header))

    def found(self, headers: list[str]) -> dict[str, list[str]]:
        """Each field, with the known headers that hold it."""
        names = [name for header in headers if (name := self.known(header))]
        return {
            field: [name for name in names if self.fields[name] == field]
            for field in dict.fromkeys(self.fields.values())
        }

    def usual_header(self, field: str) -> str:
        return next(header for header, known in self.fields.items() if known == field)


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
            "quantity": "quantity",
            "currency": "currency",
            "item-price": "amount",
            "item-tax": "vat_amount",
        },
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
    return bool(REPORTS[kind].found(headers)["currency"])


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
