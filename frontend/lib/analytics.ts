import { toFils } from "./money";
import type { Analytics, AnalyticsPoint, AnalyticsStatement, Balance, Classification, DataStatus, DeductionKey } from "./types";

export const DEDUCTION_LABEL: Record<DeductionKey, string> = {
  commission: "Commission", fulfilment: "Fulfilment", storage: "Storage", advertising: "Advertising",
  other_fees: "Other fees", vat_on_fees: "VAT on fees", vat_withheld: "VAT kept by Amazon",
  refunds: "Refunds", rebates: "Promotional rebates", penalties: "Penalties", adjustments: "Other adjustments",
  shipping_credits: "Shipping credits", reimbursements: "Reimbursements", reserve_held: "Reserve held",
  reserve_released: "Reserve released", unmapped: "Not mapped yet", unknown: "Not known to this page",
};
/** What a member can say that a held row is. */
export const CLASSIFICATION_LABEL: Record<Classification, string> = {
  ...DEDUCTION_LABEL, sale: "Sale", vat_on_sales: "VAT on sales", refunds: "Refund", rebates: "Promotional rebate",
  penalties: "Penalty", adjustments: "Other adjustment", shipping_credits: "Shipping credit",
  reimbursements: "Reimbursement", other_fees: "Other fee", unmapped: "Accept as-is, type not known",
  left_out: "Skip: it does not belong here",
};
/** Only these are in the fee drag. */
export const IS_FEE: ReadonlySet<DeductionKey> = new Set([
  "commission", "fulfilment", "storage", "advertising", "other_fees",
]);

export const NOT_COUNTED_LABEL: Record<NonNullable<AnalyticsStatement["not_counted"]>, string> = {
  same_money: "Not added up: a more detailed report has the same money",
  payout_list: "Not added up: only used to check statements",
  orders: "Not added up: orders, not payouts",
  side_list: "Not added up: a list next to the statements",
  no_statement: "Not added up: these rows name no statement",
  unknown: "Not added up",
};

interface Label {
  status: DataStatus;
  label: string;
}

export const HEALTH: Record<Analytics["health"]["state"], Label> = {
  empty: { status: "incomplete", label: "No statements" },
  discrepancy: { status: "discrepancy", label: "Totals do not match" },
  held_rows: { status: "estimated", label: "Rows held for review" },
  cannot_check: { status: "incomplete", label: "Cannot be checked" },
  matched: { status: "matched", label: "Matched to statement" },
};

export const BALANCE: Record<Balance, Label> = {
  passed: { status: "matched", label: "Matches" },
  failed: { status: "discrepancy", label: "Does not match" },
  not_possible: { status: "incomplete", label: "Cannot be checked" },
};

/** One answer for the three checks. A single mismatch outweighs the others, and no check is never a match. */
export function overallBalance({ balance, payout_list, bank }: AnalyticsStatement): Balance {
  const checks = [balance, payout_list, bank];
  return checks.includes("failed") ? "failed" : checks.includes("passed") ? "passed" : "not_possible";
}

export const statementKey = (row: AnalyticsStatement) => row.id ?? row.upload_id;
export const statementName = (row: AnalyticsStatement) =>
  row.statement_ref
  ?? (row.not_counted === "orders" ? "Orders" : row.not_counted === "side_list" ? "Record list" : "Rows without a statement");

/** The badges of a period. Empty only if everything in it was understood and matches. */
export function warnings(point: Pick<AnalyticsPoint, "held_rows" | "balance" | "statements">): Label[] {
  const found: Label[] = [];
  if (point.held_rows > 0) found.push({ status: "estimated", label: `${rowsText(point.held_rows)} held` });
  if (point.statements > 0 && point.balance !== "passed") found.push(BALANCE[point.balance]);
  return found;
}

const grouped = new Intl.NumberFormat("en-US");
export const formatCount = (value: number) => grouped.format(value);
export const rowsText = (rows: number) => `${formatCount(rows)} ${rows === 1 ? "row" : "rows"}`;

/** "-12.5" becomes "−12.5%". */
export const formatPercent = (value: string) => `${value.replace("-", "\u2212")}%`;

/** Tenths of a percent, as a whole number. */
const tenths = (value: string) => Number(value.replace(".", ""));

export interface Change {
  direction: "up" | "down" | "same";
  text: string;
}

export function changeOf(percent: string | null): Change | null {
  if (percent === null) return null;
  const size = tenths(percent);
  return { direction: size > 0 ? "up" : size < 0 ? "down" : "same", text: formatPercent(percent.replace("-", "")) };
}

/** The difference between two shares, in percentage points. */
export function pointsOf(now: string | null, before: string | null): Change | null {
  if (now === null || before === null) return null;
  const size = tenths(now) - tenths(before);
  const digits = String(Math.abs(size)).padStart(2, "0");
  return {
    direction: size > 0 ? "up" : size < 0 ? "down" : "same",
    text: `${digits.slice(0, -1)}.${digits.slice(-1)} pts`,
  };
}

/** For chart geometry only. */
export const plotPercent = (value: string | null) => (value === null ? null : tenths(value));

/** An axis step in fils, as whole or tenths of dirhams. */
export function formatFilsTick(fils: number): string {
  const dirhams = fils / 100;
  return Math.abs(dirhams) >= 1000 ? `${(dirhams / 1000).toLocaleString("en-US")}k` : dirhams.toLocaleString("en-US");
}

export const isZero = (value: string) => toFils(value) === 0n;
