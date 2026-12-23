import { toFils } from "./money.ts";
import {
  EXPENSE_CATEGORIES, type AdvisorFlag, type DataStatus, type Expense, type ExpenseList, type Me,
  type OverviewResponse,
} from "./types.ts";

/**
 * Runtime checks on backend responses. TypeScript types vanish at runtime, so
 * without these a JSON number, an unrounded Decimal or an unknown status would
 * reach the screen. A failed check rejects the request, which shows the normal
 * error card instead of a wrong figure.
 */
type Json = Record<string, unknown>;

const STATUSES: readonly DataStatus[] = ["matched", "complete", "estimated", "incomplete", "discrepancy"];
const MARKETPLACES = ["all", "amazon_ae", "noon"];
const FLAG_KINDS = ["missing_cogs", "unconfirmed_payout", "quarantined_lines"];
const BRIDGE_KINDS = ["start", "adjustment", "total"];
const ROLES = ["owner", "accountant", "viewer"];
const TOTALS = [
  "actual_operating_total", "actual_excluded_inventory_total",
  "upcoming_operating_total", "upcoming_excluded_inventory_total",
];
const TREATMENTS = ["operating", "excluded_inventory"];

function fail(field: string): never {
  throw new Error(`The server sent an unexpected value for ${field}.`);
}
function object(value: unknown, field: string): Json {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Json) : fail(field);
}
function list(value: unknown, field: string): unknown[] {
  return Array.isArray(value) ? value : fail(field);
}
function text(value: unknown, field: string) {
  if (typeof value !== "string") fail(field);
}
function flag(value: unknown, field: string) {
  if (typeof value !== "boolean") fail(field);
}
function oneOf(value: unknown, allowed: readonly string[], field: string) {
  if (typeof value !== "string" || !allowed.includes(value)) fail(field);
}
function day(value: unknown, field: string) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) fail(field);
}
/** A decimal string with at most two significant decimals. Never a JSON number. */
function amount(value: unknown, field: string) {
  if (typeof value !== "string") fail(field);
  try {
    toFils(value as string);
  } catch {
    fail(field);
  }
}

export function checkOverview(value: unknown): OverviewResponse {
  const body = object(value, "overview");
  flag(body.is_sample, "is_sample");
  oneOf(body.marketplace, MARKETPLACES, "marketplace");
  const period = object(body.period, "period");
  day(period.from, "period.from");
  day(period.to, "period.to");
  for (const key of ["net_sales_ex_vat", "contribution_after_marketplace_costs", "expected_payout"]) {
    const metric = object(body[key], key);
    amount(metric.amount, `${key}.amount`);
    oneOf(metric.status, STATUSES, `${key}.status`);
    text(metric.status_note, `${key}.status_note`);
  }
  for (const item of list(body.series, "series")) {
    const point = object(item, "series");
    day(point.date, "series.date");
    for (const key of ["sales", "marketplace_costs", "contribution"]) amount(point[key], `series.${key}`);
  }
  for (const item of list(body.profit_to_payout_bridge, "bridge")) {
    const line = object(item, "bridge");
    text(line.key, "bridge.key");
    text(line.label, "bridge.label");
    amount(line.amount, "bridge.amount");
    oneOf(line.kind, BRIDGE_KINDS, "bridge.kind");
  }
  return value as OverviewResponse;
}

export function checkFlags(value: unknown): AdvisorFlag[] {
  for (const item of list(value, "flags")) {
    const entry = object(item, "flags");
    for (const key of ["id", "title", "detail", "action_label"]) text(entry[key], `flags.${key}`);
    oneOf(entry.kind, FLAG_KINDS, "flags.kind");
    oneOf(entry.status, STATUSES, "flags.status");
    // Pages of this app only: no javascript:, https:, //host or /\host.
    if (typeof entry.action_href !== "string" || !/^\/(?![/\\])/.test(entry.action_href))
      fail("flags.action_href");
  }
  return value as AdvisorFlag[];
}

export function checkExpense(value: unknown): Expense {
  const entry = object(value, "expense");
  for (const key of ["id", "description", "note", "created_at"]) text(entry[key], `expense.${key}`);
  amount(entry.amount, "expense.amount");
  if (entry.vat_amount !== null) amount(entry.vat_amount, "expense.vat_amount");
  day(entry.date, "expense.date");
  oneOf(entry.category, EXPENSE_CATEGORIES, "expense.category");
  oneOf(entry.treatment, TREATMENTS, "expense.treatment");
  flag(entry.is_sample, "expense.is_sample");
  flag(entry.is_scheduled, "expense.is_scheduled");
  if (!Number.isSafeInteger(entry.version) || (entry.version as number) < 1) fail("expense.version");
  if (entry.reversal_of !== null) text(entry.reversal_of, "expense.reversal_of");
  return value as Expense;
}

export const checkExpenses = (value: unknown): Expense[] => list(value, "expenses").map(checkExpense);

export function checkExpenseList(value: unknown): ExpenseList {
  const body = object(value, "expense list");
  checkExpenses(body.expenses);
  const totals = object(body.totals, "totals");
  for (const key of TOTALS) amount(totals[key], `totals.${key}`);
  return value as ExpenseList;
}

export function checkMe(value: unknown): Me {
  const body = object(value, "session");
  text(object(body.user, "user").id, "user.id");
  for (const item of list(body.organizations, "organizations")) {
    const organization = object(item, "organizations");
    text(organization.id, "organizations.id");
    text(organization.name, "organizations.name");
    oneOf(organization.role, ROLES, "organizations.role");
  }
  if (body.active_organization_id !== null) text(body.active_organization_id, "active_organization_id");
  text(body.csrf_token, "csrf_token");
  return value as Me;
}
