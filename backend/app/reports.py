"""The marketplace reports that this app knows: how to recognise one by its headers, and which columns it keeps.

A column that is not listed here is dropped, whatever it is called. That is what keeps buyer data out, so add a column
only if it can never hold a buyer's name, email, phone or address.

Two of the Noon layouts follow Noon's own help pages. All other headers come from a demo workbook of the product owner.
Before a real seller uses this, all of them must be checked against real exports (see docs/IMPLEMENTATION_TRACKER.md).
"""

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Literal, get_args

from app.marketplace_accounts import Marketplace

ReportType = Literal[
    "amazon_ae_settlement_v2",
    "amazon_ae_all_orders",
    "noon_statement_detail",
    "noon_transactions",
    "noon_statement_report",
    "noon_payout_summary",
]


@dataclass(frozen=True)
class Report:
    marketplace: Marketplace
    title: str
    signature: frozenset[str]  # a sheet with a column for each of these fields is this report
    fields: dict[str, str]  # header to allowlisted field. Headers with the same field are other names for one column
    optional: frozenset[str] = frozenset()  # fields

    def found(self, headers: list[str]) -> dict[str, list[str]]:
        """Each field, with the headers that hold it."""
        names = [normal(header) for header in headers]
        return {
            field: [name for name in names if self.fields.get(name) == field]
            for field in dict.fromkeys(self.fields.values())
        }

    def usual_header(self, field: str) -> str:
        return next(header for header, known in self.fields.items() if known == field)


def _any(field: str, *headers: str) -> dict[str, str]:
    return dict.fromkeys(headers, field)


def _fee(field: str, *headers: str) -> dict[str, str]:
    """Real Noon exports can say "including VAT". The stored mapping keeps the name found, so Validate can tell."""
    return _any(field, *headers, *(f"{header}-including-vat" for header in headers))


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
        },
        optional=frozenset({"posted_at"}),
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
            "partner-sku": "marketplace_sku",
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
            **_any("marketplace_sku", "partner-sku", "partner-skus"),
            "transaction-type": "line_type",
            "currency": "currency",
            "net-proceeds": "sale_amount",
            **_fee("fee_referral", "referral-fee", "referral-fees"),
            **_fee(
                "fee_fulfilment",
                "fulfillment-&-logistic-fee",
                "fulfillment-&-logistics-fee",
                "fulfillment-&-logistics-fees",
                "fulfilment-&-logistics-fees",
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
        # Real files can have other names. Validate notices a dropped amount, because each row must add up to its total.
        optional=frozenset(
            {"item_ref", "ordered_on", "fee_name", "other_order_fee", "order_subsidy", "non_order_subsidy"}
        ),
    ),
    "noon_statement_report": Report(
        marketplace="noon",
        title="Noon statement report (demo layout)",
        signature=frozenset({"order_ref", "sale_amount", "fee_referral", "net_amount"}),
        fields={
            "statement-date": "statement_date",
            "invoice-date": "posted_on",
            "order-nr": "order_ref",
            "item-nr": "item_ref",
            "partner-sku": "marketplace_sku",
            "transaction-type": "line_type",
            "currency": "currency",
            "quantity": "quantity",
            "gross-sales-(aed)": "sale_amount",
            "noon-commission-(aed)": "fee_referral",
            "fbn-fulfillment-fee-(aed)": "fee_fulfilment",
            "shipping-/-directship-fee-(aed)": "fee_shipping",
            "payment-/-cod-fee-(aed)": "fee_payment",
            "penalties-/-adjustments-(aed)": "fee_adjustment",
            "vat-on-fees-5%-(aed)": "fee_vat",
            "net-payable-(aed)": "net_amount",
            "payout-id": "payout_ref",
        },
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
    ),
}
assert set(REPORTS) == set(get_args(ReportType))
MARKETPLACES: dict[Marketplace, str] = {"amazon_ae": "Amazon.ae", "noon": "Noon"}


def normal(header: str) -> str:
    """Forgives what a spreadsheet program changes: capitals, spaces at the ends, and a space or _ for a hyphen."""
    return re.sub(r"[\s_-]+", "-", unicodedata.normalize("NFKC", header).strip().casefold())


def recognise(headers: list[str]) -> ReportType | None:
    for kind, report in REPORTS.items():
        found = report.found(headers)
        if all(found[field] for field in report.signature):
            return kind
    return None


def field_of(kind: ReportType, header: str) -> str | None:
    """None means that the column is dropped."""
    return REPORTS[kind].fields.get(normal(header))


def missing(kind: ReportType, headers: list[str]) -> list[str]:
    report = REPORTS[kind]
    return [
        report.usual_header(field)
        for field, names in report.found(headers).items()
        if not names and field not in report.optional
    ]


def repeated(kind: ReportType, headers: list[str]) -> list[str]:
    """Columns that are kept and appear twice, also under another name, so it is unclear which one counts."""
    return [" / ".join(dict.fromkeys(names)) for names in REPORTS[kind].found(headers).values() if len(names) > 1]


def mapping(kind: ReportType, headers: list[str]) -> dict[str, str]:
    """What is stored. It has the names from the list above only, never a name that came from a file."""
    present = {normal(header) for header in headers}
    return {header: field for header, field in REPORTS[kind].fields.items() if header in present}


def fingerprint(headers: list[str]) -> str:
    """Tells one layout of a report from another without keeping its headers."""
    return hashlib.sha256(json.dumps([normal(header) for header in headers]).encode()).hexdigest()
