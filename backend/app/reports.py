"""The marketplace reports that this app knows: how to recognise one by its headers, and which columns it keeps.

A column that is not listed here is dropped, whatever it is called. That is what keeps buyer data out, so add a column
only if it can never hold a buyer's name, email, phone or address.

The headers come from a demo workbook of the product owner. Before a real seller uses this, they must be checked against
real exports (see docs/IMPLEMENTATION_TRACKER.md).
"""

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Literal, get_args

from app.marketplace_accounts import Marketplace

ReportType = Literal["amazon_ae_settlement_v2", "amazon_ae_all_orders"]


@dataclass(frozen=True)
class Report:
    marketplace: Marketplace
    title: str
    signature: frozenset[str]  # a sheet with all of these is this report
    fields: dict[str, str]  # header to allowlisted field
    optional: frozenset[str] = frozenset()

    @property
    def required(self) -> list[str]:
        return [header for header in self.fields if header not in self.optional]


REPORTS: dict[ReportType, Report] = {
    "amazon_ae_settlement_v2": Report(
        marketplace="amazon_ae",
        title="Amazon.ae settlement report (V2)",
        signature=frozenset({"settlement-id", "amount-type", "amount-description", "amount"}),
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
        optional=frozenset({"posted-date-time"}),
    ),
    "amazon_ae_all_orders": Report(
        marketplace="amazon_ae",
        title="Amazon.ae all orders report",
        signature=frozenset({"amazon-order-id", "purchase-date", "item-price"}),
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
}
assert set(REPORTS) == set(get_args(ReportType))
MARKETPLACES: dict[Marketplace, str] = {"amazon_ae": "Amazon.ae", "noon": "Noon"}


def normal(header: str) -> str:
    """Forgives what a spreadsheet program changes: capitals, spaces at the ends, and a space or _ for a hyphen."""
    return re.sub(r"[\s_-]+", "-", unicodedata.normalize("NFKC", header).strip().casefold())


def recognise(headers: list[str]) -> ReportType | None:
    found = {normal(header) for header in headers}
    return next((kind for kind, report in REPORTS.items() if report.signature <= found), None)


def field_of(kind: ReportType, header: str) -> str | None:
    """None means that the column is dropped."""
    return REPORTS[kind].fields.get(normal(header))


def missing(kind: ReportType, headers: list[str]) -> list[str]:
    found = {normal(header) for header in headers}
    return [header for header in REPORTS[kind].required if header not in found]


def repeated(kind: ReportType, headers: list[str]) -> list[str]:
    """Columns that are needed and appear twice, so it is unclear which one counts."""
    names = [normal(header) for header in headers]
    return [header for header in REPORTS[kind].fields if names.count(header) > 1]


def mapping(kind: ReportType, headers: list[str]) -> dict[str, str]:
    """What is stored. It has the names from the list above only, never a name that came from a file."""
    found = {normal(header) for header in headers}
    return {header: field for header, field in REPORTS[kind].fields.items() if header in found}


def fingerprint(headers: list[str]) -> str:
    """Tells one layout of a report from another without keeping its headers."""
    return hashlib.sha256(json.dumps([normal(header) for header in headers]).encode()).hexdigest()
