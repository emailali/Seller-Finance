"""The example on the public page. Its figures must be what the app really says about that file."""

import json
import os
from pathlib import Path

from test_analytics import analytics
from test_identification import add_account, identify, inspected, map_columns
from test_importing import confirm, preview
from test_validation import validate

FRONTEND = Path(__file__).parents[2] / "frontend"
CSV = FRONTEND / "public" / "sample-amazon-settlement.csv"
SAMPLE = FRONTEND / "lib" / "sample-report.json"
DECEMBER = {"from": "2026-12-01", "to": "2026-12-31"}


def what_the_app_says(person) -> dict:
    upload = inspected(person, CSV.read_bytes())
    assert identify(person, upload, add_account(person)).json()["report_type"] == "amazon_ae_settlement_v2"
    map_columns(person, upload)
    validate(person, upload)
    shown = preview(person, upload).json()
    assert confirm(person, upload, shown["preview_fingerprint"]).status_code == 200
    seen = analytics(person, **DECEMBER)
    overview = person.get("/v1/overview", params={**DECEMBER, "marketplace": "all"}).json()
    (statement,) = shown["converted"]["statements"]
    figures, contribution = seen["figures"], overview["contribution_after_marketplace_costs"]
    assert (contribution["amount"], seen["health"]["state"]) == (None, "discrepancy")
    deductions = {row["key"]: row["amount"] for row in seen["deductions"] if row["amount"] != "0.00"}
    return {
        "rows": {name: shown["rows"][name] for name in ("read", "converted", "held_for_review")},
        "gross_sales": figures["gross_sales"]["amount"],
        "vat_on_sales": seen["vat_on_sales_in_payout"],
        "deductions": deductions,
        "net_payout": figures["net_payout"]["amount"],
        "fee_drag_percent": figures["fee_drag"]["percent"],
        "unmapped": shown["converted"]["unmapped_labels"],
        "held": [
            {name: item[name] for name in ("row_number", "label", "amount", "detail")}
            for item in shown["held_for_review"]["items"]
        ],
        "stated_total": statement["stated_total"],
        "read_total": statement["read_total"],
        "difference": statement["difference"],
        "vat_on_sales_range": [figures["vat"]["on_sales_lowest"], figures["vat"]["on_sales_highest"]],
        "lines_without_vat_facts": figures["vat"]["lines_without_vat_facts"],
        "contribution_range": [contribution["lowest"], contribution["highest"]],
    }


def test_the_public_example_is_what_the_app_says(owner_browser):
    """After a change on purpose, run it once with UPDATE_SAMPLE=1 and check the figures by hand."""
    found = what_the_app_says(owner_browser)
    if os.environ.get("UPDATE_SAMPLE"):
        SAMPLE.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
    assert json.loads(SAMPLE.read_text(encoding="utf-8")) == found


def test_the_public_example_by_hand():
    """By hand: 320 + 180 + 95 sold, 48 + 27 + 14.25 - 14.25 commission, 24 + 18 + 12 for fulfilment,
    and 36.50 that nobody can place."""
    shown = json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert (shown["gross_sales"], shown["vat_on_sales"], shown["net_payout"]) == ("595.00", "16.00", "350.50")
    assert shown["deductions"] == {
        "commission": "75.00",
        "fulfilment": "54.00",
        "refunds": "95.00",
        "unmapped": "36.50",
    }
    assert (shown["stated_total"], shown["read_total"], shown["difference"]) == ("328.50", "350.50", "22.00")
    assert shown["vat_on_sales_range"] == ["16.00", "24.57"]  # 180.00 / 1.05 * 0.05 = 8.57 more
