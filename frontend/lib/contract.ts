import { toFils } from "./money.ts";
import {
  BALANCES, LINE_TYPES, QUARANTINE_REASONS, type Validation,
  EXPENSE_CATEGORIES, FILE_PROBLEMS, REPORT_PROBLEMS, REPORT_TYPES, SELLER_MARKETPLACES, UPLOAD_FILE_TYPES,
  UPLOAD_STATES, type AdvisorFlag, type DataStatus, type Expense,
  type ExpenseList, type Identification, type Inspection, type MarketplaceAccount, type Me, type OverviewResponse, type Upload, type UploadFile, type UploadList,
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
/** A count or a size. Never an amount of money. */
function count(value: unknown, field: string, least = 1) {
  if (!Number.isSafeInteger(value) || (value as number) < least) fail(field);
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
  count(entry.version, "expense.version");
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

export function checkUploadFile(value: unknown): UploadFile {
  const file = object(value, "file");
  for (const key of ["id", "created_at", "raw_expires_at"]) text(file[key], `file.${key}`);
  oneOf(file.file_type, UPLOAD_FILE_TYPES, "file.file_type");
  count(file.size_bytes, "file.size_bytes");
  if (typeof file.sha256 !== "string" || !/^[0-9a-f]{64}$/.test(file.sha256)) fail("file.sha256");
  // A missing value must not read as "not deleted yet" or as "deleted".
  if (file.raw_deleted_at !== null) text(file.raw_deleted_at, "file.raw_deleted_at");
  return value as UploadFile;
}

export function checkUpload(value: unknown): Upload {
  const upload = object(value, "upload");
  for (const key of ["id", "created_at"]) text(upload[key], `upload.${key}`);
  oneOf(upload.state, UPLOAD_STATES, "upload.state");
  if (upload.failure_code !== null) text(upload.failure_code, "upload.failure_code");
  list(upload.files, "upload.files").forEach(checkUploadFile);
  return value as Upload;
}

export function checkUploadList(value: unknown): UploadList {
  const body = object(value, "upload list");
  list(body.uploads, "uploads").forEach(checkUpload);
  const limits = object(body.limits, "limits");
  for (const key of ["max_file_bytes", "max_files"]) count(limits[key], `limits.${key}`);
  for (const type of list(limits.file_types, "limits.file_types")) oneOf(type, UPLOAD_FILE_TYPES, "limits.file_types");
  return value as UploadList;
}

export function checkInspection(value: unknown): Inspection {
  const body = object(value, "inspection");
  checkUpload(body.upload);
  for (const item of list(body.files, "files")) {
    const file = object(item, "files");
    text(file.file_id, "files.file_id");
    // A missing value must not read as "no problem".
    if (file.problem !== null) {
      const problem = object(file.problem, "files.problem");
      oneOf(problem.code, FILE_PROBLEMS, "files.problem.code");
      text(problem.detail, "files.problem.detail");
    }
    if (file.encoding !== null) oneOf(file.encoding, ["utf-8", "utf-16"], "files.encoding");
    if (file.delimiter !== null) oneOf(file.delimiter, [",", ";", "\t", "|"], "files.delimiter");
    for (const part of list(file.sheets, "files.sheets")) {
      const sheet = object(part, "sheets");
      if (sheet.name !== null) text(sheet.name, "sheets.name");
      flag(sheet.is_hidden, "sheets.is_hidden");
      for (const key of ["rows", "columns", "formula_cells"]) count(sheet[key], `sheets.${key}`, 0);
      if (sheet.header_row !== null) count(sheet.header_row, "sheets.header_row");
      for (const header of list(sheet.headers, "sheets.headers")) text(header, "sheets.headers");
    }
  }
  return value as Inspection;
}

export function checkMarketplaceAccount(value: unknown): MarketplaceAccount {
  const account = object(value, "account");
  text(account.id, "account.id");
  oneOf(account.marketplace, SELLER_MARKETPLACES, "account.marketplace");
  text(account.display_name, "account.display_name");
  return value as MarketplaceAccount;
}

export const checkMarketplaceAccounts = (value: unknown): MarketplaceAccount[] =>
  list(value, "accounts").map(checkMarketplaceAccount);

export function checkIdentification(value: unknown): Identification {
  const body = object(value, "identification");
  checkUpload(body.upload);
  text(body.marketplace_account_id, "marketplace_account_id");
  if (body.report_type !== null) oneOf(body.report_type, REPORT_TYPES, "report_type");
  for (const item of list(body.files, "files")) {
    const file = object(item, "files");
    text(file.file_id, "files.file_id");
    // A missing value must not read as "no problem".
    if (file.problem !== null) {
      const problem = object(file.problem, "files.problem");
      oneOf(problem.code, REPORT_PROBLEMS, "files.problem.code");
      text(problem.detail, "files.problem.detail");
    }
    for (const part of list(file.sheets, "files.sheets")) {
      const sheet = object(part, "sheets");
      if (sheet.name !== null) text(sheet.name, "sheets.name");
      flag(sheet.is_hidden, "sheets.is_hidden");
      flag(sheet.is_used, "sheets.is_used");
      if (sheet.report_type !== null) oneOf(sheet.report_type, REPORT_TYPES, "sheets.report_type");
      if (sheet.header_row !== null) count(sheet.header_row, "sheets.header_row");
      for (const entry of list(sheet.columns, "sheets.columns")) {
        const column = object(entry, "columns");
        text(column.header, "columns.header");
        // A missing value must not read as "dropped".
        if (column.field !== null) text(column.field, "columns.field");
      }
    }
  }
  return value as Identification;
}

const orNull = (value: unknown, check: (value: unknown, name: string) => void, name: string) => {
  if (value !== null) check(value, name);
};

export function checkValidation(value: unknown): Validation {
  const body = object(value, "validation");
  checkUpload(body.upload);
  text(body.marketplace_account_id, "marketplace_account_id");
  oneOf(body.report_type, REPORT_TYPES, "report_type");
  for (const entry of Object.values(object(body.problems, "problems"))) {
    const problem = object(entry, "problems");
    oneOf(problem.code, REPORT_PROBLEMS, "problems.code");
    text(problem.detail, "problems.detail");
  }
  const rows = object(body.rows, "rows");
  for (const key of ["read", "understood", "quarantined"]) count(rows[key], `rows.${key}`, 0);
  for (const number of Object.values(object(rows.ignored, "rows.ignored"))) count(number, "rows.ignored");
  for (const item of list(body.statements, "statements")) {
    const statement = object(item, "statements");
    orNull(statement.statement_ref, text, "statements.statement_ref");
    for (const key of ["period_start", "period_end"]) orNull(statement[key], day, `statements.${key}`);
    for (const key of ["quarantined_amount", "read_total"]) amount(statement[key], `statements.${key}`);
    for (const key of ["stated_total", "difference"]) orNull(statement[key], amount, `statements.${key}`);
    oneOf(statement.balance, BALANCES, "statements.balance");
    for (const part of list(statement.totals, "statements.totals")) {
      const total = object(part, "totals");
      oneOf(total.line_type, LINE_TYPES, "totals.line_type");
      count(total.lines, "totals.lines");
      amount(total.amount, "totals.amount");
    }
  }
  for (const item of list(body.payouts, "payouts")) {
    const payout = object(item, "payouts");
    text(payout.payout_ref, "payouts.payout_ref");
    orNull(payout.paid_on, day, "payouts.paid_on");
    amount(payout.amount, "payouts.amount");
  }
  if (body.orders !== null) {
    const orders = object(body.orders, "orders");
    for (const key of ["orders", "quantity"]) count(orders[key], `orders.${key}`, 0);
    for (const key of ["item_price", "vat"]) amount(orders[key], `orders.${key}`);
    if (orders.item_price_includes_vat !== null) fail("orders.item_price_includes_vat");
  }
  for (const item of list(body.quarantined, "quarantined")) {
    const row = object(item, "quarantined");
    for (const key of ["file_id", "detail"]) text(row[key], `quarantined.${key}`);
    for (const key of ["sheet", "label", "order_ref"]) orNull(row[key], text, `quarantined.${key}`);
    count(row.row_number, "quarantined.row_number");
    oneOf(row.reason, QUARANTINE_REASONS, "quarantined.reason");
    orNull(row.amount, amount, "quarantined.amount");
  }
  for (const item of list(body.unknown_labels, "unknown_labels")) {
    const entry = object(item, "unknown_labels");
    orNull(entry.label, text, "unknown_labels.label");
    count(entry.rows, "unknown_labels.rows");
    amount(entry.amount, "unknown_labels.amount");
  }
  return value as Validation;
}
