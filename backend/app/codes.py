"""Every list of codes that the API sends and the frontend checks. The Python types are the source.

Run `python -m app.codes ../frontend/lib/codes.ts` in backend/ after a change to one of them. A test fails until then.
"""

import json
import sys
from pathlib import Path
from typing import Any, get_args

from app.analytics import Classification, DeductionKey, Health, InvoicedVat, NotCounted
from app.balance import Balance
from app.currencies import Found
from app.decisions import Fate
from app.engine import Status
from app.flags import FlagKind, FlagTarget
from app.identification import Needs, ReportProblem
from app.inspect_worker import CURRENCIES
from app.inspection import ColumnLook, Note, Problem
from app.issues import IssueKind
from app.leads import Marketplace as LeadMarketplace
from app.leads import Region
from app.lifecycle import Match, MatchReason, Stage, StageReason, Step
from app.lines import Ignored, LineType, Reason, SideKind, SideState
from app.marketplace_accounts import Marketplace
from app.overview import BridgeKey, Warned
from app.payouts import ExpectedFrom, Origin, PayoutState
from app.products import CostState
from app.reconciliation import Arrival, Outcome
from app.reports import NEEDED, REPORTS, ReportType
from app.uploads import FileType, State
from app.validation import Action, ToCheck

CODES: dict[str, Any] = {
    "DATA_STATUSES": Status,
    "SELLER_MARKETPLACES": Marketplace,
    "UPLOAD_FILE_TYPES": FileType,
    "UPLOAD_STATES": State,
    "FILE_PROBLEMS": Problem,
    "REPORT_PROBLEMS": ReportProblem,
    "UPLOAD_NEEDS": Needs,
    "CURRENCIES_FOUND": Found,
    "COLUMN_LOOKS": ColumnLook,
    "REPORT_TYPES": ReportType,
    "LINE_TYPES": LineType,
    "HELD_REASONS": Reason,
    "IGNORED_REASONS": Ignored,
    "BALANCES": Balance,
    "LIVE_CHECKS": ToCheck,
    "FILE_NOTES": Note,
    "SIDE_KINDS": SideKind,
    "SIDE_STATES": SideState,
    "DEDUCTIONS": DeductionKey,
    "HEALTH_STATES": Health.model_fields["state"].annotation,
    "NOT_COUNTED": NotCounted,
    "INVOICE_STATES": InvoicedVat.model_fields["state"].annotation,
    "ORDER_STAGES": Stage,
    "STAGE_REASONS": StageReason,
    "ORDER_MATCHES": Match,
    "MATCH_REASONS": MatchReason,
    "ORDER_STEPS": Step,
    "CLASSIFICATIONS": Classification,
    "HELD_ROW_ACTIONS": Action,
    "DECISION_FATES": Fate,
    "FIGURE_REASONS": Warned,
    "BRIDGE_STEPS": BridgeKey,
    "PAYOUT_ORIGINS": Origin,
    "EXPECTED_FROM": ExpectedFrom,
    "PAYOUT_STATES": PayoutState,
    "ARRIVALS": Arrival,
    "CHECK_OUTCOMES": Outcome,
    "COST_STATES": CostState,
    "FLAG_KINDS": FlagKind,
    "FLAG_TARGETS": FlagTarget,
    "LEAD_REGIONS": Region,
    "ISSUE_KINDS": IssueKind,
    "LEAD_MARKETPLACES": LeadMarketplace,
}


def typescript() -> str:
    blocks = ["// Written by backend/app/codes.py from the types of the API. Do not edit it by hand.\n"]
    for name, codes in CODES.items():
        lines = "".join(f"  {json.dumps(code)},\n" for code in get_args(codes))
        blocks.append(f"export const {name} = [\n{lines}] as const;\n")
    codes = " ".join(CURRENCIES)
    blocks.append(
        "// Of ISO 4217, those that the app takes: with two decimals or none.\n"
        f'export const CURRENCIES = {json.dumps(codes)}.split(" ");\n'
    )
    report_fields = {
        kind: {"fields": list(dict.fromkeys(report.fields.values())), "needed": NEEDED[kind]}
        for kind, report in REPORTS.items()
    }
    blocks.append(
        "// What a column of each report can hold, and what a sheet must have: one field of each group.\n"
        f"export const REPORT_FIELDS = {json.dumps(report_fields, indent=2)} as const;\n"
    )
    return "\n".join(blocks)


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(typescript(), encoding="utf-8")
