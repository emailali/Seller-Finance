import { sumAmounts, toFils } from "./money.ts";
import {
  BALANCES, BRIDGE_STEPS, CLASSIFICATIONS, COLUMN_LOOKS, CURRENCIES_FOUND, DATA_STATUSES as STATUSES, DECISION_FATES, DEDUCTIONS, FIGURE_REASONS,
  FILE_NOTES, FILE_PROBLEMS, FLAG_KINDS, FLAG_TARGETS, HEALTH_STATES, HELD_REASONS, HELD_ROW_ACTIONS, INVOICE_STATES, LINE_TYPES, LIVE_CHECKS, MATCH_REASONS,
  NOT_COUNTED, ORDER_MATCHES, ORDER_STAGES, ORDER_STEPS, REPORT_PROBLEMS, REPORT_TYPES, SELLER_MARKETPLACES,
  SIDE_KINDS, SIDE_STATES, STAGE_REASONS, UPLOAD_FILE_TYPES, UPLOAD_NEEDS, UPLOAD_STATES,
} from "./codes.ts";
import {
  EXPENSE_CATEGORIES, type AddedMember, type AdvisorFlag, type Analytics, type Currencies, type Expense, type ExpenseList, type HeldRows, type Identification,
  type ImportResult, type Inspection, type MarketplaceAccount, type Me, type OrderDetail, type OrderPage,
  type OverviewResponse, type PasswordSaved, type Preview, type TeamMember, type Upload,
  type SavedHistory, type UploadFile, type UploadList, type Validation,
} from "./types.ts";

/**
 * Runtime checks on backend responses. TypeScript types vanish at runtime, so
 * without these a JSON number, an unrounded Decimal or an unknown status would
 * reach the screen. A failed check rejects the request, which shows the normal
 * error card instead of a wrong figure.
 *
 * A code that only describes something is different: a newer server may have
 * one that this page does not know yet. `known` replaces it and goes on.
 */
export type Json = Record<string, unknown>;

const MARKETPLACES = ["all", "amazon_ae", "noon"];
const ROLES = ["owner", "accountant", "viewer"];
const TOTALS = [
  "actual_operating_total", "actual_excluded_inventory_total",
  "upcoming_operating_total", "upcoming_excluded_inventory_total",
];
const TREATMENTS = ["operating", "excluded_inventory"];

export function fail(field: string): never {
  throw new Error(`The server sent an unexpected value for ${field}.`);
}
export function object(value: unknown, field: string): Json {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Json) : fail(field);
}
export function list(value: unknown, field: string): unknown[] {
  return Array.isArray(value) ? value : fail(field);
}
export function text(value: unknown, field: string) {
  if (typeof value !== "string") fail(field);
}
export function flag(value: unknown, field: string) {
  if (typeof value !== "boolean") fail(field);
}
export function oneOf(value: unknown, allowed: readonly string[], field: string) {
  if (typeof value !== "string" || !allowed.includes(value)) fail(field);
}
/** Never logs an amount, a name or anything else that is not a short code. */
export function known(part: Json, key: string, allowed: readonly string[], fallback: string | null, field = key) {
  const code = part[key];
  if (typeof code !== "string") fail(field);
  if (allowed.includes(code)) return;
  report(field, code, fallback);
  part[key] = fallback;
}
function report(field: string, code: string, used: string | null) {
  const safe = /^[a-z0-9_]{1,60}$/.test(code) ? code : "(not a code)";
  console.warn(JSON.stringify({ event: "unknown_api_code", field, code: safe, used }));
}
export function day(value: unknown, field: string) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) fail(field);
}
/** An amount without its currency, or with something that is no code, must not reach the screen. */
export function currency(value: unknown, field = "currency") {
  if (typeof value !== "string" || !/^[A-Z]{3}$/.test(value)) fail(field);
}
/** A count or a size. Never an amount of money. */
export function count(value: unknown, field: string, least = 1) {
  if (!Number.isSafeInteger(value) || (value as number) < least) fail(field);
}
/** A decimal string with at most two significant decimals. Never a JSON number. */
export function amount(value: unknown, field: string) {
  if (typeof value !== "string") fail(field);
  try {
    toFils(value as string);
  } catch {
    fail(field);
  }
}

function checkBetween(value: unknown, field: string): Json {
  const figure = object(value, field);
  for (const end of ["lowest", "highest"]) amount(figure[end], `${field}.${end}`);
  if (toFils(figure.lowest as string) > toFils(figure.highest as string)) fail(`${field}.lowest`);
  return figure;
}
/** An amount next to a range, or a range without its "not known", would show a guess as a fact. */
export function checkFigure(value: unknown, field: string): Json {
  const figure = checkBetween(value, field);
  if (figure.amount !== null) {
    amount(figure.amount, `${field}.amount`);
    if (figure.amount !== figure.lowest || figure.amount !== figure.highest) fail(`${field}.amount`);
  }
  return figure;
}

export function checkOverview(value: unknown): OverviewResponse {
  const body = object(value, "overview");
  currency(body.currency);
  flag(body.is_sample, "is_sample");
  oneOf(body.marketplace, MARKETPLACES, "marketplace");
  const period = object(body.period, "period");
  for (const key of ["from", "to"]) day(period[key], `period.${key}`);
  for (const key of ["statements", "lines_without_vat_facts", "held_rows"]) count(body[key], key, 0);
  if (body.latest_statement_on !== null) day(body.latest_statement_on, "latest_statement_on");
  for (const key of ["net_sales_ex_vat", "marketplace_costs", "contribution_after_marketplace_costs", "expected_payout"]) {
    const metric = checkFigure(body[key], key);
    known(metric, "status", STATUSES, "incomplete", `${key}.status`);
    metric.reasons = list(metric.reasons, `${key}.reasons`).filter((reason) => {
      if ((FIGURE_REASONS as readonly unknown[]).includes(reason)) return true;
      report(`${key}.reasons`, String(reason), null);
      return false;
    });
  }
  for (const item of list(body.points, "points")) {
    const point = object(item, "points");
    for (const key of ["from", "to"]) day(point[key], `points.${key}`);
    for (const key of ["sales", "marketplace_costs", "contribution"]) checkBetween(point[key], `points.${key}`);
    known(point, "status", STATUSES, "incomplete", "points.status");
  }
  flag(body.points_are_months, "points_are_months");
  for (const item of list(body.payout_bridge, "payout_bridge")) {
    known(checkFigure(item, "payout_bridge"), "key", BRIDGE_STEPS, "unknown", "payout_bridge.key");
  }
  return value as OverviewResponse;
}

export function checkCurrencies(value: unknown): Currencies {
  const body = object(value, "currencies");
  currency(body.current, "currencies.current");
  for (const item of list(body.saved, "currencies.saved")) {
    const saved = object(item, "currencies.saved");
    currency(saved.currency, "currencies.saved.currency");
    for (const key of ["reports", "expenses"]) count(saved[key], `currencies.saved.${key}`, 0);
  }
  return value as Currencies;
}

export function checkFlags(value: unknown): AdvisorFlag[] {
  for (const item of list(value, "flags")) {
    const entry = object(item, "flags");
    known(entry, "kind", FLAG_KINDS, "unknown", "flags.kind");
    known(entry, "status", STATUSES, "incomplete", "flags.status");
    if (entry.check !== null) known(entry, "check", LIVE_CHECKS, null, "flags.check");
    if (entry.target !== null) known(entry, "target", FLAG_TARGETS, null, "flags.target");
    if (entry.amount !== null) amount(entry.amount, "flags.amount");
    for (const key of ["count", "other_count"]) count(entry[key], `flags.${key}`, 0);
    for (const name of list(entry.names, "flags.names")) text(name, "flags.names");
  }
  return value as AdvisorFlag[];
}

export function checkExpense(value: unknown): Expense {
  const entry = object(value, "expense");
  for (const key of ["id", "description", "note", "created_at"]) text(entry[key], `expense.${key}`);
  amount(entry.amount, "expense.amount");
  currency(entry.currency, "expense.currency");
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
  currency(body.currency);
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

export function checkPasswordSaved(value: unknown): PasswordSaved {
  const saved = object(value, "password");
  if (saved.me !== null) checkMe(saved.me);
  if (typeof saved.other_devices_signed_out !== "boolean") fail("password.other_devices_signed_out");
  return value as PasswordSaved;
}

function checkMember(value: unknown): TeamMember {
  const member = object(value, "member");
  text(member.user_id, "member.user_id");
  if (member.email !== null) text(member.email, "member.email");
  oneOf(member.role, ROLES, "member.role");
  text(member.added_at, "member.added_at");
  if (typeof member.pending !== "boolean") fail("member.pending");
  return value as TeamMember;
}

export const checkMembers = (value: unknown): TeamMember[] => list(value, "members").map(checkMember);

export function checkAddedMember(value: unknown): AddedMember {
  const { invitation } = object(value, "member");
  if (invitation !== null) oneOf(invitation, ["link", "notice", "not_sent"], "member.invitation");
  return checkMember(value) as AddedMember;
}

export function checkUploadFile(value: unknown): UploadFile {
  const file = object(value, "file");
  for (const key of ["id", "created_at", "raw_expires_at"]) text(file[key], `file.${key}`);
  known(file, "file_type", UPLOAD_FILE_TYPES, "unknown", "file.file_type");
  count(file.size_bytes, "file.size_bytes");
  if (typeof file.sha256 !== "string" || !/^[0-9a-f]{64}$/.test(file.sha256)) fail("file.sha256");
  // A missing value must not read as "not deleted yet" or as "deleted".
  if (file.raw_deleted_at !== null) text(file.raw_deleted_at, "file.raw_deleted_at");
  file.refused_code ??= null;
  if (file.refused_code !== null)
    known(file, "refused_code", [...FILE_PROBLEMS, ...REPORT_PROBLEMS], "unknown", "file.refused_code");
  return value as UploadFile;
}

export function checkUpload(value: unknown): Upload {
  const upload = object(value, "upload");
  for (const key of ["id", "created_at"]) text(upload[key], `upload.${key}`);
  known(upload, "state", UPLOAD_STATES, "unknown", "upload.state");
  if (upload.failure_code !== null) text(upload.failure_code, "upload.failure_code");
  if (upload.report_type !== null) known(upload, "report_type", REPORT_TYPES, "unknown", "upload.report_type");
  upload.marketplace_account_id ??= null;
  orNull(upload.marketplace_account_id, text, "upload.marketplace_account_id");
  for (const key of ["currency", "currency_found"]) {
    upload[key] ??= null;
    orNull(upload[key], currency, `upload.${key}`);
  }
  upload.currency_note ??= null;
  orNull(upload.currency_note, text, "upload.currency_note");
  upload.currency_note_is_unread ??= false;
  flag(upload.currency_note_is_unread, "upload.currency_note_is_unread");
  list(upload.files, "upload.files").forEach(checkUploadFile);
  return value as Upload;
}

export function checkSavedHistory(value: unknown): SavedHistory {
  const body = object(value, "saved history");
  if (body.marketplace_account_id !== null) text(body.marketplace_account_id, "history.marketplace_account_id");
  for (const key of ["uploads", "saved_reports", "decisions", "confirmed_payouts"]) count(body[key], `history.${key}`, 0);
  return value as SavedHistory;
}

export function checkUploadList(value: unknown): UploadList {
  const body = object(value, "upload list");
  list(body.uploads, "uploads").forEach(checkUpload);
  const limits = object(body.limits, "limits");
  for (const key of ["max_file_bytes", "max_files"]) count(limits[key], `limits.${key}`);
  // This page cannot send a type that it does not know, so it does not offer it.
  limits.file_types = list(limits.file_types, "limits.file_types")
    .filter((type) => (UPLOAD_FILE_TYPES as readonly unknown[]).includes(type));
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
      known(problem, "code", FILE_PROBLEMS, "unknown", "files.problem.code");
      text(problem.detail, "files.problem.detail");
    }
    if (file.encoding !== null) known(file, "encoding", ["utf-8", "utf-16"], null, "files.encoding");
    if (file.delimiter !== null) known(file, "delimiter", [",", ";", "\t", "|"], null, "files.delimiter");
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
  if (body.report_type !== null) known(body, "report_type", REPORT_TYPES, "unknown");
  for (const key of ["currency", "currency_found", "needs"]) body[key] ??= null;
  orNull(body.currency, currency, "currency");
  if (body.currency_found !== null) {
    const said = object(body.currency_found, "currency_found");
    known(said, "found", CURRENCIES_FOUND, "unknown", "currency_found.found");
    for (const code of list(said.codes, "currency_found.codes")) currency(code, "currency_found.codes");
    orNull(said.suggested, currency, "currency_found.suggested");
    orNull(said.note, text, "currency_found.note");
    flag(said.is_unread, "currency_found.is_unread");
  }
  if (body.needs !== null) known(body, "needs", UPLOAD_NEEDS, "unknown");
  for (const item of list(body.files, "files")) {
    const file = object(item, "files");
    text(file.file_id, "files.file_id");
    // A missing value must not read as "no problem".
    if (file.problem !== null) {
      const problem = object(file.problem, "files.problem");
      known(problem, "code", [...FILE_PROBLEMS, ...REPORT_PROBLEMS], "unknown", "files.problem.code");
      text(problem.detail, "files.problem.detail");
    }
    file.reports = list(file.reports ?? [], "files.reports").filter((kind) => (REPORT_TYPES as readonly unknown[]).includes(kind));
    for (const part of list(file.sheets, "files.sheets")) {
      const sheet = object(part, "sheets");
      if (sheet.name !== null) text(sheet.name, "sheets.name");
      flag(sheet.is_hidden, "sheets.is_hidden");
      flag(sheet.is_used, "sheets.is_used");
      count(sheet.number, "sheets.number");
      count(sheet.rows, "sheets.rows", 0);
      if (sheet.suggested_report !== null)
        known(sheet, "suggested_report", REPORT_TYPES, "unknown", "sheets.suggested_report");
      if (sheet.report_type !== null) known(sheet, "report_type", REPORT_TYPES, "unknown", "sheets.report_type");
      if (sheet.header_row !== null) count(sheet.header_row, "sheets.header_row");
      for (const entry of list(sheet.columns, "sheets.columns")) {
        const column = object(entry, "columns");
        text(column.header, "columns.header");
        count(column.number, "columns.number");
        if (column.looks_like !== null) known(column, "looks_like", COLUMN_LOOKS, "unknown", "columns.looks_like");
        if (column.suggested !== null) text(column.suggested, "columns.suggested");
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

export const orNull = (value: unknown, check: (value: unknown, name: string) => void, name: string) => {
  if (value !== null) check(value, name);
};

function checkTotals(value: unknown) {
  for (const part of list(value, "totals")) {
    const total = object(part, "totals");
    known(total, "line_type", LINE_TYPES, "unknown", "totals.line_type");
    count(total.lines, "totals.lines");
    amount(total.amount, "totals.amount");
  }
}

function checkSides(value: unknown, field: string) {
  for (const part of list(value, field)) {
    const side = object(part, field);
    known(side, "kind", SIDE_KINDS, "unknown", `${field}.kind`);
    known(side, "state", SIDE_STATES, "unknown", `${field}.state`);
    count(side.rows, `${field}.rows`);
    count(side.rows_without_amount, `${field}.rows_without_amount`, 0);
    amount(side.amount, `${field}.amount`);
  }
}

function checkReading(body: Json) {
  checkUpload(body.upload);
  text(body.marketplace_account_id, "marketplace_account_id");
  known(body, "report_type", REPORT_TYPES, "unknown");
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
    known(statement, "balance", BALANCES, "not_possible", "statements.balance");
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
    orders.without_price ??= 0;
    count(orders.without_price, "orders.without_price", 0);
    if (orders.discount != null) amount(orders.discount, "orders.discount");
    if (orders.item_price_includes_vat !== null) fail("orders.item_price_includes_vat");
  }

  converted.costs ??= null;
  if (converted.costs !== null) count(object(converted.costs, "costs").products, "costs.products", 0);
  converted.side_records ??= [];
  checkSides(converted.side_records, "side_records");
  // An upload that was saved earlier has none of these.
  converted.unmapped_labels ??= [];
  for (const item of list(converted.unmapped_labels, "unmapped_labels")) {
    const entry = object(item, "unmapped_labels");
    orNull(entry.label, text, "unmapped_labels.label");
    count(entry.rows, "unmapped_labels.rows");
    amount(entry.amount, "unmapped_labels.amount");
  }
  body.file_notes ??= [];
  for (const item of list(body.file_notes, "file_notes")) {
    const note = object(item, "file_notes");
    for (const key of ["file_id", "detail"]) text(note[key], `file_notes.${key}`);
    known(note, "code", FILE_NOTES, "unknown", "file_notes.code");
  }

  const held = object(body.held_for_review, "held_for_review");
  count(held.rows, "held_for_review.rows", 0);
  amount(held.amount, "held_for_review.amount");
  for (const item of list(held.reasons, "reasons")) {
    const reason = object(item, "reasons");
    known(reason, "reason", HELD_REASONS, "unknown", "reasons.reason");
    text(reason.detail, "reasons.detail");
    count(reason.rows, "reasons.rows");
    amount(reason.amount, "reasons.amount");
  }
  for (const item of list(held.items, "items")) {
    const row = object(item, "items");
    for (const key of ["file_id", "detail"]) text(row[key], `items.${key}`);
    for (const key of ["sheet", "label", "order_ref"]) orNull(row[key], text, `items.${key}`);
    count(row.row_number, "items.row_number");
    row.sheet_number ??= 1;
    count(row.sheet_number, "items.sheet_number");
    row.posted_on ??= null;
    orNull(row.posted_on, day, "items.posted_on");
    row.action ??= "unknown";
    if (row.action !== "unknown") known(row, "action", HELD_ROW_ACTIONS, "unknown", "items.action");
    known(row, "reason", HELD_REASONS, "unknown", "items.reason");
    orNull(row.amount, amount, "items.amount");
  }
  for (const item of list(body.to_check_on_a_live_export, "to_check_on_a_live_export")) {
    const check = object(item, "to_check_on_a_live_export");
    known(check, "code", LIVE_CHECKS, "unknown", "to_check_on_a_live_export.code");
    text(check.detail, "to_check_on_a_live_export.detail");
  }
}

function checkReplaces(value: unknown) {
  const replaces = object(value, "replaces");
  replaces.side_records ??= 0;
  for (const key of ["order_lines", "side_records"]) count(replaces[key], `replaces.${key}`, 0);
  for (const item of list(replaces.statements, "replaces.statements")) {
    const statement = object(item, "replaces.statements");
    text(statement.statement_ref, "replaces.statement_ref");
    count(statement.lines, "replaces.lines", 0);
    amount(statement.total, "replaces.total");
    statement.currency ??= null;
    orNull(statement.currency, currency, "replaces.currency");
  }
}

const DECISION_KINDS = ["classification", "adjustment"] as const;

/** Of a preview and of a saved result. */
function checkRebuild(body: Json) {
  if (body.rebuild !== null) {
    const rebuild = object(body.rebuild, "rebuild");
    for (const id of list(rebuild.replaced_uploads, "rebuild.replaced_uploads")) text(id, "rebuild.replaced_uploads");
    flag(rebuild.changes_nothing, "rebuild.changes_nothing");
    // An upload that was saved earlier has none.
    rebuild.prior_currencies ??= [];
    for (const code of list(rebuild.prior_currencies, "rebuild.prior_currencies")) currency(code, "rebuild.prior_currencies");
    for (const name of ["prior", "rebuilt"]) {
      const side = object(rebuild[name], `rebuild.${name}`);
      for (const part of ["converted", "waiting", "manual"]) {
        count(side[`${part}_rows`], `rebuild.${part}_rows`, 0);
        amount(side[`${part}_amount`], `rebuild.${part}_amount`);
      }
    }
  }
  for (const item of list(body.decisions, "decisions")) {
    const decision = object(item, "decisions");
    for (const key of ["decision_id", "statement_ref"]) text(decision[key], `decisions.${key}`);
    for (const key of ["label", "order_ref"]) orNull(decision[key], text, `decisions.${key}`);
    known(decision, "fate", DECISION_FATES, "unknown", "decisions.fate");
    flag(decision.follows_report, "decisions.follows_report");
    count(decision.row_number, "decisions.row_number");
    oneOf(decision.kind, DECISION_KINDS, "decisions.kind");
    known(decision, "classification", CLASSIFICATIONS, "unknown", "decisions.classification");
    amount(decision.amount, "decisions.amount");
    for (const part of list(decision.report, "decisions.report")) {
      const line = object(part, "decisions.report");
      if (line.classification !== null)
        known(line, "classification", CLASSIFICATIONS, "unknown", "decisions.report.classification");
      amount(line.amount, "decisions.report.amount");
    }
  }
}

export function checkHeldRows(value: unknown): HeldRows {
  const body = object(value, "held_rows");
  flag(body.can_change, "held_rows.can_change");
  for (const key of ["waiting", "decided"]) count(body[key], `held_rows.${key}`, 0);
  for (const item of list(body.rows, "held_rows.rows")) {
    const row = object(item, "held_rows.rows");
    for (const key of ["id", "file_id", "detail"]) text(row[key], `held_rows.${key}`);
    for (const key of ["statement_ref", "label", "order_ref"]) orNull(row[key], text, `held_rows.${key}`);
    for (const key of ["sheet_number", "row_number"]) count(row[key], `held_rows.${key}`);
    orNull(row.posted_on, day, "held_rows.posted_on");
    orNull(row.amount, amount, "held_rows.amount");
    known(row, "reason", HELD_REASONS, "unknown", "held_rows.reason");
    known(row, "action", HELD_ROW_ACTIONS, "unknown", "held_rows.action");
    // A choice that this page cannot name is not offered.
    row.choices = list(row.choices, "held_rows.choices")
      .filter((name) => (CLASSIFICATIONS as readonly unknown[]).includes(name));
    if (row.decision !== null) {
      const decision = object(row.decision, "held_rows.decision");
      oneOf(decision.kind, DECISION_KINDS, "held_rows.decision.kind");
      known(decision, "classification", CLASSIFICATIONS, "unknown", "held_rows.decision.classification");
      amount(decision.amount, "held_rows.decision.amount");
      text(decision.decided_at, "held_rows.decision.decided_at");
      flag(decision.is_carried, "held_rows.decision.is_carried");
    }
  }
  return value as HeldRows;
}

export function checkValidation(value: unknown): Validation {
  const body = object(value, "validation");
  checkReading(body);
  for (const entry of Object.values(object(body.problems, "problems"))) {
    const problem = object(entry, "problems");
    known(problem, "code", [...FILE_PROBLEMS, ...REPORT_PROBLEMS], "unknown", "problems.code");
    text(problem.detail, "problems.detail");
  }
  return value as Validation;
}

export function checkPreview(value: unknown): Preview {
  checkValidation(value);
  const body = object(value, "preview");
  orNull(body.preview_fingerprint, text, "preview_fingerprint");
  // Missing is not the same as "no amounts".
  if (body.currency !== null) currency(body.currency);
  for (const key of ["needs_period", "can_repeat"]) {
    body[key] ??= false;
    flag(body[key], key);
  }
  checkReplaces(body.replaces);
  checkRebuild(body);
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
    count(sheet.sheet_number, "unused_sheets.sheet_number");
    count(sheet.rows, "unused_sheets.rows", 0);
    orNull(sheet.sheet, text, "unused_sheets.sheet");
    if (sheet.report_type !== null) known(sheet, "report_type", REPORT_TYPES, "unknown", "unused_sheets.report_type");
  }
  body.seller ??= { found: [], known: [], is_other: false };
  const seller = object(body.seller, "seller");
  for (const key of ["found", "known"]) for (const number of list(seller[key], `seller.${key}`)) text(number, `seller.${key}`);
  flag(seller.is_other, "seller.is_other");
  return value as Preview;
}

export function checkImportResult(value: unknown): ImportResult {
  const body = object(value, "result");
  checkReading(body);
  text(body.confirmed_at, "confirmed_at");
  checkReplaces(body.replaced);
  checkRebuild(body);
  return value as ImportResult;
}

function percent(value: unknown, field: string) {
  if (typeof value !== "string" || !/^-?\d+\.\d$/.test(value)) fail(field);
}

/** One line for every deduction that this page does not know, so that the sum still leads to the payout. */
function joinUnknown(deductions: Analytics["deductions"]): Analytics["deductions"] {
  const others = deductions.filter(({ key }) => key === "unknown");
  if (others.length === 0) return deductions;
  return [
    ...deductions.filter(({ key }) => key !== "unknown"),
    { key: "unknown", amount: sumAmounts(others.map((item) => item.amount)), percent_of_sales: null },
  ];
}

export function checkAnalytics(value: unknown): Analytics {
  const body = object(value, "analytics");
  currency(body.currency);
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
  known(health, "state", HEALTH_STATES, "cannot_check", "health.state");
  counts(health, ["statements", "held_rows", "uploads_waiting"], "health");
  counts(object(health.balances, "health.balances"), [...BALANCES], "health.balances");
  orNull(health.last_saved_at, text, "health.last_saved_at");

  const figures = object(body.figures, "figures");
  for (const name of ["gross_sales", "net_payout"]) {
    const figure = object(figures[name], name);
    amount(figure.amount, `${name}.amount`);
    orNull(figure.previous, amount, `${name}.previous`);
    orNull(figure.change_percent, percent, `${name}.change_percent`);
    known(figure, "status", STATUSES, "incomplete", `${name}.status`);
  }
  for (const name of ["fee_drag", "held"]) {
    const figure = object(figures[name], name);
    orNull(figure.percent, percent, `${name}.percent`);
    orNull(figure.previous, percent, `${name}.previous`);
    known(figure, "status", STATUSES, "incomplete", `${name}.status`);
  }
  const held = object(figures.held, "held");
  counts(held, ["rows", "rows_read", "rows_without_amount"], "held");
  amount(held.amount, "held.amount");
  const vat = object(figures.vat, "vat");
  amounts(vat, [
    "on_sales", "on_fees", "sales_without_vat_facts", "fees_without_vat_facts", "on_sales_lowest", "on_sales_highest",
    "on_fees_lowest", "on_fees_highest", "withheld",
  ], "vat");
  const byHand = object(figures.by_hand, "by_hand");
  counts(byHand, ["rows", "typed_rows", "rebuilt_statements"], "by_hand");
  amounts(byHand, ["amount", "typed_amount"], "by_hand");
  const bank = object(figures.bank, "bank");
  counts(bank, ["confirmed_statements", "statements"], "bank");
  for (const name of ["amount", "difference"]) orNull(bank[name], amount, `bank.${name}`);
  counts(vat, ["lines_without_vat_facts"], "vat");
  known(vat, "status", STATUSES, "incomplete", "vat.status");
  vat.invoiced ??= { state: "no_invoice", invoices: 0, vat: null, difference: null };
  const invoiced = object(vat.invoiced, "vat.invoiced");
  known(invoiced, "state", INVOICE_STATES, "unknown", "vat.invoiced.state");
  count(invoiced.invoices, "vat.invoiced.invoices", 0);
  for (const key of ["vat", "difference"]) orNull(invoiced[key], amount, `vat.invoiced.${key}`);

  for (const item of list(body.points, "points")) {
    const point = object(item, "points");
    range(point, "points");
    amounts(point, ["gross_sales", "net_payout", "held_amount", "vat_on_sales", "vat_on_fees"], "points");
    counts(point, ["statements", "held_rows", "converted_rows", "lines_without_vat_facts"], "points");
    orNull(point.fee_drag_percent, percent, "points.fee_drag_percent");
    orNull(point.held_percent, percent, "points.held_percent");
    known(point, "balance", BALANCES, "not_possible", "points.balance");
  }
  flag(body.points_are_months, "points_are_months");

  for (const item of list(body.deductions, "deductions")) {
    const deduction = object(item, "deductions");
    amount(deduction.amount, "deductions.amount");
    orNull(deduction.percent_of_sales, percent, "deductions.percent_of_sales");
    known(deduction, "key", DEDUCTIONS, "unknown", "deductions.key");
  }
  body.deductions = joinUnknown(body.deductions as Analytics["deductions"]);
  amount(body.vat_on_sales_in_payout, "vat_on_sales_in_payout");

  for (const item of list(body.statements, "statements")) {
    const row = object(item, "statements");
    orNull(row.id, text, "statements.id");
    text(row.upload_id, "statements.upload_id");
    orNull(row.statement_ref, text, "statements.statement_ref");
    oneOf(row.marketplace, SELLER_MARKETPLACES, "statements.marketplace");
    text(row.account, "statements.account");
    known(row, "report_type", REPORT_TYPES, "unknown", "statements.report_type");
    orNull(row.period_start, day, "statements.period_start");
    day(row.ended_on, "statements.ended_on");
    flag(row.is_counted, "statements.is_counted");
    if (row.not_counted !== null) known(row, "not_counted", NOT_COUNTED, "unknown", "statements.not_counted");
    amounts(row, ["gross_sales", "net_payout", "held_amount", "manual_amount", "typed_amount"], "statements");
    flag(row.is_rebuilt, "statements.is_rebuilt");
    orNull(row.stated_payout, amount, "statements.stated_payout");
    orNull(row.difference, amount, "statements.difference");
    orNull(row.bank_amount, amount, "statements.bank_amount");
    counts(row, ["held_rows", "converted_rows", "manual_rows"], "statements");
    for (const name of ["balance", "payout_list", "bank"]) known(row, name, BALANCES, "not_possible", `statements.${name}`);
    const deductions = object(row.deductions, "statements.deductions");
    const others: string[] = [];
    for (const [name, value] of Object.entries(deductions)) {
      amount(value, "statements.deductions");
      if ((DEDUCTIONS as readonly string[]).includes(name)) continue;
      report("statements.deductions", name, "unknown");
      others.push(value as string);
      delete deductions[name];
    }
    if (others.length > 0) deductions.unknown = sumAmounts(others);
  }
  count(body.statements_total, "statements_total", 0);
  orNull(body.latest_statement_on, day, "latest_statement_on");
  return value as Analytics;
}

function checkOrderItem(value: unknown) {
  const item = object(value, "items");
  oneOf(item.marketplace, SELLER_MARKETPLACES, "items.marketplace");
  for (const key of ["account_id", "account", "order_ref"]) text(item[key], `items.${key}`);
  for (const key of ["sku", "other_sku"]) orNull(item[key], text, `items.${key}`);
  if (item.quantity !== null) count(item.quantity, "items.quantity", 0);
  for (const key of ["sold_on", "last_posted_on"]) orNull(item[key], day, `items.${key}`);
  known(item, "stage", ORDER_STAGES, "unknown", "items.stage");
  if (item.stage_reason !== null) known(item, "stage_reason", STAGE_REASONS, null, "items.stage_reason");
  known(item, "match", ORDER_MATCHES, "unknown", "items.match");
  item.match_reasons = list(item.match_reasons, "items.match_reasons")
    .filter((reason) => (MATCH_REASONS as readonly unknown[]).includes(reason));
  for (const key of ["is_partly_refunded", "is_rebuilt", "has_conflict"]) flag(item[key], `items.${key}`);
  for (const key of ["held_rows", "manual_rows"]) count(item[key], `items.${key}`, 0);
  orNull(item.order_price, amount, "items.order_price");
  for (const key of ["net_in_range", "net_total", "refund_total", "refund_requested", "held_amount"])
    amount(item[key], `items.${key}`);
  for (const part of list(item.statements, "items.statements")) {
    const statement = object(part, "items.statements");
    for (const key of ["id", "statement_ref"]) text(statement[key], `items.statements.${key}`);
    flag(statement.is_in_range, "items.statements.is_in_range");
  }
}

export function checkOrders(value: unknown): OrderPage {
  const body = object(value, "orders");
  currency(body.currency);
  const period = object(body.period, "period");
  for (const key of ["from", "to"]) day(period[key], `period.${key}`);
  oneOf(body.marketplace, MARKETPLACES, "marketplace");
  const strip = object(body.strip, "strip");
  for (const key of ["net_payout", "without_order", "reserve_held"]) amount(strip[key], `strip.${key}`);
  for (const part of list(strip.stages, "strip.stages")) {
    const stage = object(part, "strip.stages");
    known(stage, "stage", ORDER_STAGES, "unknown", "strip.stage");
    count(stage.items, "strip.stages.items", 0);
    for (const key of ["net_in_range", "order_price", "refund_total", "refund_requested"])
      amount(stage[key], `strip.stages.${key}`);
  }
  for (const part of list(strip.matches, "strip.matches")) {
    const match = object(part, "strip.matches");
    known(match, "match", ORDER_MATCHES, "unknown", "strip.match");
    for (const key of ["items", "needs_orders_export"]) count(match[key], `strip.matches.${key}`, 0);
    amount(match.net_in_range, "strip.matches.net_in_range");
  }
  checkSides(strip.lists, "strip.lists");
  list(body.items, "items").forEach(checkOrderItem);
  for (const key of ["total", "offset"]) count(body[key], key, 0);
  return value as OrderPage;
}

export function checkOrder(value: unknown): OrderDetail {
  const body = object(value, "order");
  currency(body.currency);
  oneOf(body.marketplace, SELLER_MARKETPLACES, "order.marketplace");
  for (const key of ["account", "order_ref"]) text(body[key], `order.${key}`);
  for (const part of list(body.items, "items")) {
    checkOrderItem(part);
    const item = part as Json;
    for (const line of list(item.steps, "steps")) {
      const step = object(line, "steps");
      known(step, "step", ORDER_STEPS, "unknown", "steps.step");
      for (const key of ["amount", "manual_amount"]) amount(step[key], `steps.${key}`);
    }
    if (item.charged !== null) {
      const charged = object(item.charged, "charged");
      oneOf(charged.source, ["statement", "orders_export"], "charged.source");
      for (const key of ["products", "marketplace_paid"]) amount(charged[key], `charged.${key}`);
      for (const key of ["shipping", "vat", "seller_discounts", "buyer_paid"])
        orNull(charged[key], amount, `charged.${key}`);
    }
  }
  for (const part of list(body.statements, "statements")) {
    const statement = object(part, "statements");
    for (const key of ["id", "statement_ref"]) text(statement[key], `statements.${key}`);
    orNull(statement.period_start, day, "statements.period_start");
    day(statement.ended_on, "statements.ended_on");
    amount(statement.amount, "statements.amount");
    for (const key of ["balance", "bank"]) known(statement, key, BALANCES, "not_possible", `statements.${key}`);
    for (const key of ["is_bank_confirmed", "is_rebuilt"]) flag(statement[key], `statements.${key}`);
  }
  for (const part of list(body.records, "records")) {
    const record = object(part, "records");
    known(record, "kind", SIDE_KINDS, "unknown", "records.kind");
    known(record, "state", SIDE_STATES, "unknown", "records.state");
    for (const key of ["status_text", "record_ref", "sku", "label"]) orNull(record[key], text, `records.${key}`);
    day(record.happened_on, "records.happened_on");
    orNull(record.amount, amount, "records.amount");
  }
  for (const part of list(body.held_rows, "held_rows")) {
    const row = object(part, "held_rows");
    for (const key of ["upload_id", "detail"]) text(row[key], `held_rows.${key}`);
    known(row, "reason", HELD_REASONS, "unknown", "held_rows.reason");
    for (const key of ["label", "sku"]) orNull(row[key], text, `held_rows.${key}`);
    for (const key of ["amount", "decided_amount"]) orNull(row[key], amount, `held_rows.${key}`);
    if (row.decision !== null) known(row, "decision", CLASSIFICATIONS, "unknown", "held_rows.decision");
    flag(row.is_adjustment, "held_rows.is_adjustment");
  }
  return value as OrderDetail;
}
