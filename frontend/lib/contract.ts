import { toFils } from "./money.ts";
import {
  DEDUCTIONS, HEALTH_STATES, NOT_COUNTED, type Analytics,
  BALANCES, HELD_REASONS, LINE_TYPES, LIVE_CHECKS, type ImportResult, type Preview, type Validation,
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
  if (upload.report_type !== null) oneOf(upload.report_type, REPORT_TYPES, "upload.report_type");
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
      for (const key of ["missing_columns", "double_columns"]) {
        for (const header of list(sheet[key], `sheets.${key}`)) text(header, `sheets.${key}`);
      }
    }
  }
  return value as Identification;
}

const orNull = (value: unknown, check: (value: unknown, name: string) => void, name: string) => {
  if (value !== null) check(value, name);
};

function checkTotals(value: unknown) {
  for (const part of list(value, "totals")) {
    const total = object(part, "totals");
    oneOf(total.line_type, LINE_TYPES, "totals.line_type");
    count(total.lines, "totals.lines");
    amount(total.amount, "totals.amount");
  }
}

function checkReading(body: Json) {
  checkUpload(body.upload);
  text(body.marketplace_account_id, "marketplace_account_id");
  oneOf(body.report_type, REPORT_TYPES, "report_type");
  const rows = object(body.rows, "rows");
  for (const key of ["read", "converted", "held_for_review"]) count(rows[key], `rows.${key}`, 0);
  for (const number of Object.values(object(rows.ignored, "rows.ignored"))) count(number, "rows.ignored");

  const converted = object(body.converted, "converted");
  checkTotals(converted.totals);
  for (const item of list(converted.statements, "statements")) {
    const statement = object(item, "statements");
    orNull(statement.statement_ref, text, "statements.statement_ref");
    for (const key of ["period_start", "period_end"]) orNull(statement[key], day, `statements.${key}`);
    flag(statement.period_is_from_rows, "statements.period_is_from_rows");
    count(statement.rows_without_date, "statements.rows_without_date", 0);
    for (const fact of list(statement.unclear, "statements.unclear")) text(fact, "statements.unclear");
    for (const key of ["held_amount", "read_total"]) amount(statement[key], `statements.${key}`);
    for (const key of ["stated_total", "difference"]) orNull(statement[key], amount, `statements.${key}`);
    oneOf(statement.balance, BALANCES, "statements.balance");
    checkTotals(statement.totals);
  }
  for (const item of list(converted.payouts, "payouts")) {
    const payout = object(item, "payouts");
    text(payout.payout_ref, "payouts.payout_ref");
    orNull(payout.paid_on, day, "payouts.paid_on");
    amount(payout.amount, "payouts.amount");
  }
  if (converted.orders !== null) {
    const orders = object(converted.orders, "orders");
    for (const key of ["orders", "quantity"]) count(orders[key], `orders.${key}`, 0);
    for (const key of ["item_price", "vat"]) amount(orders[key], `orders.${key}`);
    if (orders.item_price_includes_vat !== null) fail("orders.item_price_includes_vat");
  }

  const held = object(body.held_for_review, "held_for_review");
  count(held.rows, "held_for_review.rows", 0);
  amount(held.amount, "held_for_review.amount");
  for (const item of list(held.reasons, "reasons")) {
    const reason = object(item, "reasons");
    oneOf(reason.reason, HELD_REASONS, "reasons.reason");
    text(reason.detail, "reasons.detail");
    count(reason.rows, "reasons.rows");
    amount(reason.amount, "reasons.amount");
  }
  for (const item of list(held.unknown_labels, "unknown_labels")) {
    const entry = object(item, "unknown_labels");
    orNull(entry.label, text, "unknown_labels.label");
    count(entry.rows, "unknown_labels.rows");
    amount(entry.amount, "unknown_labels.amount");
  }
  for (const item of list(held.items, "items")) {
    const row = object(item, "items");
    for (const key of ["file_id", "detail"]) text(row[key], `items.${key}`);
    for (const key of ["sheet", "label", "order_ref"]) orNull(row[key], text, `items.${key}`);
    count(row.row_number, "items.row_number");
    oneOf(row.reason, HELD_REASONS, "items.reason");
    orNull(row.amount, amount, "items.amount");
  }
  for (const item of list(body.to_check_on_a_live_export, "to_check_on_a_live_export")) {
    const check = object(item, "to_check_on_a_live_export");
    oneOf(check.code, LIVE_CHECKS, "to_check_on_a_live_export.code");
    text(check.detail, "to_check_on_a_live_export.detail");
  }
}

function checkReplaces(value: unknown) {
  const replaces = object(value, "replaces");
  count(replaces.order_lines, "replaces.order_lines", 0);
  for (const item of list(replaces.statements, "replaces.statements")) {
    const statement = object(item, "replaces.statements");
    text(statement.statement_ref, "replaces.statement_ref");
    count(statement.lines, "replaces.lines", 0);
    amount(statement.total, "replaces.total");
  }
}

export function checkValidation(value: unknown): Validation {
  const body = object(value, "validation");
  checkReading(body);
  for (const entry of Object.values(object(body.problems, "problems"))) {
    const problem = object(entry, "problems");
    oneOf(problem.code, REPORT_PROBLEMS, "problems.code");
    text(problem.detail, "problems.detail");
  }
  return value as Validation;
}

export function checkPreview(value: unknown): Preview {
  checkValidation(value);
  const body = object(value, "preview");
  orNull(body.preview_fingerprint, text, "preview_fingerprint");
  checkReplaces(body.replaces);
  for (const key of ["dropped_columns", "missing_columns"]) {
    for (const item of list(body[key], key)) {
      const sheet = object(item, key);
      text(sheet.file_id, `${key}.file_id`);
      orNull(sheet.sheet, text, `${key}.sheet`);
      for (const header of list(sheet.headers, `${key}.headers`)) text(header, `${key}.headers`);
    }
  }
  for (const item of list(body.unused_sheets, "unused_sheets")) {
    const sheet = object(item, "unused_sheets");
    text(sheet.file_id, "unused_sheets.file_id");
    orNull(sheet.sheet, text, "unused_sheets.sheet");
    if (sheet.report_type !== null) oneOf(sheet.report_type, REPORT_TYPES, "unused_sheets.report_type");
  }
  return value as Preview;
}

export function checkImportResult(value: unknown): ImportResult {
  const body = object(value, "result");
  checkReading(body);
  text(body.confirmed_at, "confirmed_at");
  checkReplaces(body.replaced);
  return value as ImportResult;
}

function percent(value: unknown, field: string) {
  if (typeof value !== "string" || !/^-?\d+\.\d$/.test(value)) fail(field);
}

export function checkAnalytics(value: unknown): Analytics {
  const body = object(value, "analytics");
  const range = (part: unknown, field: string) => {
    const { from, to } = object(part, field);
    day(from, `${field}.from`);
    day(to, `${field}.to`);
  };
  const amounts = (part: Json, names: string[], field: string) => {
    for (const name of names) amount(part[name], `${field}.${name}`);
  };
  const counts = (part: Json, names: string[], field: string) => {
    for (const name of names) count(part[name], `${field}.${name}`, 0);
  };
  range(body.period, "period");
  range(body.previous_period, "previous_period");
  oneOf(body.marketplace, MARKETPLACES, "marketplace");

  const health = object(body.health, "health");
  oneOf(health.state, HEALTH_STATES, "health.state");
  counts(health, ["statements", "held_rows", "uploads_waiting"], "health");
  counts(object(health.balances, "health.balances"), [...BALANCES], "health.balances");
  orNull(health.last_saved_at, text, "health.last_saved_at");

  const figures = object(body.figures, "figures");
  for (const name of ["gross_sales", "net_payout"]) {
    const figure = object(figures[name], name);
    amount(figure.amount, `${name}.amount`);
    orNull(figure.previous, amount, `${name}.previous`);
    orNull(figure.change_percent, percent, `${name}.change_percent`);
    oneOf(figure.status, STATUSES, `${name}.status`);
  }
  for (const name of ["fee_drag", "held"]) {
    const figure = object(figures[name], name);
    orNull(figure.percent, percent, `${name}.percent`);
    orNull(figure.previous, percent, `${name}.previous`);
    oneOf(figure.status, STATUSES, `${name}.status`);
  }
  const held = object(figures.held, "held");
  counts(held, ["rows", "rows_read", "rows_without_amount"], "held");
  amount(held.amount, "held.amount");
  const vat = object(figures.vat, "vat");
  amounts(vat, ["on_sales", "on_fees", "sales_without_vat_facts", "fees_without_vat_facts"], "vat");
  counts(vat, ["lines_without_vat_facts"], "vat");
  oneOf(vat.status, STATUSES, "vat.status");

  for (const item of list(body.points, "points")) {
    const point = object(item, "points");
    range(point, "points");
    amounts(point, ["gross_sales", "net_payout", "held_amount", "vat_on_sales", "vat_on_fees"], "points");
    counts(point, ["statements", "held_rows", "converted_rows", "lines_without_vat_facts"], "points");
    orNull(point.fee_drag_percent, percent, "points.fee_drag_percent");
    orNull(point.held_percent, percent, "points.held_percent");
    oneOf(point.balance, BALANCES, "points.balance");
  }
  flag(body.points_are_months, "points_are_months");

  for (const item of list(body.deductions, "deductions")) {
    const deduction = object(item, "deductions");
    oneOf(deduction.key, DEDUCTIONS, "deductions.key");
    amount(deduction.amount, "deductions.amount");
    orNull(deduction.percent_of_sales, percent, "deductions.percent_of_sales");
  }
  amount(body.vat_on_sales_in_payout, "vat_on_sales_in_payout");

  for (const item of list(body.statements, "statements")) {
    const row = object(item, "statements");
    orNull(row.id, text, "statements.id");
    text(row.upload_id, "statements.upload_id");
    orNull(row.statement_ref, text, "statements.statement_ref");
    oneOf(row.marketplace, SELLER_MARKETPLACES, "statements.marketplace");
    text(row.account, "statements.account");
    oneOf(row.report_type, REPORT_TYPES, "statements.report_type");
    orNull(row.period_start, day, "statements.period_start");
    day(row.ended_on, "statements.ended_on");
    flag(row.is_counted, "statements.is_counted");
    orNull(row.not_counted, (reason, field) => oneOf(reason, NOT_COUNTED, field), "statements.not_counted");
    amounts(row, ["gross_sales", "net_payout", "held_amount"], "statements");
    orNull(row.stated_payout, amount, "statements.stated_payout");
    orNull(row.difference, amount, "statements.difference");
    counts(row, ["held_rows", "converted_rows"], "statements");
    for (const name of ["balance", "payout_list", "bank"]) oneOf(row[name], BALANCES, `statements.${name}`);
    for (const [name, value] of Object.entries(object(row.deductions, "statements.deductions"))) {
      oneOf(name, DEDUCTIONS, "statements.deductions");
      amount(value, `statements.deductions.${name}`);
    }
  }
  count(body.statements_total, "statements_total", 0);
  orNull(body.latest_statement_on, day, "latest_statement_on");
  return value as Analytics;
}
