import type { DecimalString } from "./money";
import type { Period } from "./period";

/** Wire types. Field names are snake_case to match Pydantic models. */

export type Marketplace = "all" | "amazon_ae" | "noon";
export const MARKETPLACE_LABEL: Record<Marketplace, string> = {
  all: "all marketplaces", amazon_ae: "Amazon.ae", noon: "Noon",
};

/** Provenance of a figure, or the state of a record. */
export type DataStatus = "matched" | "complete" | "estimated" | "incomplete" | "discrepancy";

export interface Metric {
  amount: DecimalString;
  status: DataStatus;
  /** One line on why the figure has this status. */
  status_note: string;
}

export interface SeriesPoint {
  date: string;
  sales: DecimalString;
  marketplace_costs: DecimalString;
  contribution: DecimalString;
}

export interface BridgeLine {
  key: string;
  label: string;
  /** Signed: negative amounts reduce the payout. */
  amount: DecimalString;
  kind: "start" | "adjustment" | "total";
}

export interface AdvisorFlag {
  id: string;
  kind: "missing_cogs" | "unconfirmed_payout" | "quarantined_lines";
  status: DataStatus;
  title: string;
  detail: string;
  action_label: string;
  action_href: string;
}

export interface OverviewResponse {
  is_sample: boolean;
  period: Period;
  marketplace: Marketplace;
  net_sales_ex_vat: Metric;
  contribution_after_marketplace_costs: Metric;
  expected_payout: Metric;
  series: SeriesPoint[];
  profit_to_payout_bridge: BridgeLine[];
}

export const EXPENSE_CATEGORIES = [
  "Rent", "Salaries", "Marketing", "Packaging", "Shipping outside marketplace",
  "Utilities", "Software", "Professional services", "Other",
] as const;
export type ExpenseCategory = (typeof EXPENSE_CATEGORIES)[number];

export type ExpenseTreatment = "operating" | "excluded_inventory";

export interface ExpenseInput {
  /** What was paid, including any VAT. */
  amount: DecimalString;
  /** VAT inside `amount`, as a person entered it. Null means not known. Never worked out from a rate. */
  vat_amount: DecimalString | null;
  description: string;
  date: string;
  category: ExpenseCategory;
  note: string;
  treatment: ExpenseTreatment;
}

export interface Expense extends ExpenseInput {
  id: string;
  created_at: string;
  is_sample: boolean;
  /** Set on an offsetting entry: the id of the entry it cancels. */
  reversal_of: string | null;
  /** Dated after today in the UAE when the server answered. */
  is_scheduled: boolean;
  /** Goes up with every change. An edit sends the one it started from. */
  version: number;
}

/** Worked out by the server. Upcoming amounts are in no actual total. */
export interface ExpenseTotals {
  actual_operating_total: DecimalString;
  actual_excluded_inventory_total: DecimalString;
  upcoming_operating_total: DecimalString;
  upcoming_excluded_inventory_total: DecimalString;
}

export interface ExpenseList {
  expenses: Expense[];
  totals: ExpenseTotals;
}

export type Role = "owner" | "accountant" | "viewer";

export interface Organization {
  id: string;
  name: string;
  role: Role;
}

/** Who is signed in, and the organization the session works in. */
export interface Me {
  user: { id: string };
  organizations: Organization[];
  active_organization_id: string | null;
  csrf_token: string;
}

export const UPLOAD_FILE_TYPES = ["csv", "xlsx"] as const;
export type UploadFileType = (typeof UPLOAD_FILE_TYPES)[number];

/** An upload only moves forward. The last four are final. */
export const UPLOAD_STATES = [
  "uploaded", "inspected", "identified", "mapped", "validated", "previewed", "confirmed", "processing",
  "processed", "failed", "cancelled", "expired",
] as const;
export type UploadState = (typeof UPLOAD_STATES)[number];

/** The server never learns the file's name, because it can hold a person's name. */
export interface UploadFile {
  id: string;
  file_type: UploadFileType;
  size_bytes: number;
  sha256: string;
  created_at: string;
  raw_expires_at: string;
  /** When the file store confirmed the deletion. Null means that the raw file may still exist. */
  raw_deleted_at: string | null;
}

export interface Upload {
  id: string;
  /** Takes files only while it is "uploaded". */
  state: UploadState;
  failure_code: string | null;
  /** Known once the report was identified. */
  report_type: ReportType | null;
  created_at: string;
  files: UploadFile[];
}

export interface UploadList {
  uploads: Upload[];
  limits: { max_file_bytes: number; max_files: number; file_types: UploadFileType[] };
}

/** Why a file was refused. `detail` is the sentence to show. */
export const FILE_PROBLEMS = [
  "has_password", "has_macros", "has_external_links", "has_embedded_files", "unsafe_path", "expands_too_much",
  "too_many_parts", "too_many_sheets", "too_many_rows", "too_many_columns", "cell_too_long", "too_complex", "too_slow",
  "unknown_encoding", "not_text", "no_table", "broken_file",
] as const;

export interface InspectedSheet {
  /** Null for a CSV file. */
  name: string | null;
  is_hidden: boolean;
  /** Rows with something in them, the header included. */
  rows: number;
  columns: number;
  /** A guess: the fullest of the first rows. Null if the sheet is empty. */
  header_row: number | null;
  headers: string[];
  formula_cells: number;
}

export interface InspectedFile {
  file_id: string;
  problem: { code: (typeof FILE_PROBLEMS)[number]; detail: string } | null;
  encoding: "utf-8" | "utf-16" | null;
  delimiter: "," | ";" | "\t" | "|" | null;
  sheets: InspectedSheet[];
}

/** The server shows `files` once and does not keep it. */
export interface Inspection {
  upload: Upload;
  files: InspectedFile[];
}

export const SELLER_MARKETPLACES = ["amazon_ae", "noon"] as const;

export interface MarketplaceAccount {
  id: string;
  marketplace: (typeof SELLER_MARKETPLACES)[number];
  display_name: string;
}

export const REPORT_TYPES = [
  "amazon_ae_settlement_v2", "amazon_ae_all_orders", "noon_statement_detail", "noon_transactions",
  "noon_statement_report", "noon_payout_summary",
] as const;
export type ReportType = (typeof REPORT_TYPES)[number];

export const REPORT_PROBLEMS = [
  ...FILE_PROBLEMS, "unknown_report", "already_processed", "no_rows", "too_many_statements",
] as const;

export interface ReportSheet {
  name: string | null;
  is_hidden: boolean;
  report_type: ReportType | null;
  /** False for a sheet that is not the chosen report. Say so, because nothing of it is imported. */
  is_used: boolean;
  header_row: number | null;
  /** A column without a field is dropped. Empty for a sheet that is not used. */
  columns: { header: string; field: string | null }[];
  /** Rows that need one of these will be held for review. The upload goes on. */
  missing_columns: string[];
  /** Two columns for one thing. Only the rows in which they differ will be held for review. */
  double_columns: string[];
}

/** The answer of both Identify and Map. Shown once and not kept. */
export interface Identification {
  upload: Upload;
  marketplace_account_id: string;
  /** Null if a file could not be identified. */
  report_type: ReportType | null;
  files: {
    file_id: string;
    problem: { code: (typeof REPORT_PROBLEMS)[number]; detail: string } | null;
    sheets: ReportSheet[];
  }[];
}

export const LINE_TYPES = ["sale", "refund", "fee", "vat", "reserve_held", "reserve_released", "adjustment"] as const;
export const HELD_REASONS = [
  "unknown_line_type", "unreadable_amount", "unreadable_date", "unreadable_reference", "missing_sku",
  "unsupported_currency", "amounts_do_not_add_up", "conflicting_signs", "conflicting_columns",
  "conflicting_statement_facts", "duplicate_payout", "period_already_imported",
] as const;
export const BALANCES = ["passed", "failed", "not_possible"] as const;
export const LIVE_CHECKS = [
  "noon_fee_sign", "noon_partner_sku_header", "amazon_item_price_vat", "date_format", "amazon_labels",
  "noon_sales_vat", "amazon_fee_vat",
] as const;

export interface LineTotal {
  line_type: (typeof LINE_TYPES)[number];
  lines: number;
  amount: string;
}

/** What the rows of an upload say: what was converted, and what is held for review. None of these amounts is a profit. */
export interface Reading {
  marketplace_account_id: string;
  report_type: ReportType;
  /** read = converted + ignored + held_for_review */
  rows: { read: number; converted: number; ignored: Record<string, number>; held_for_review: number };
  converted: {
    totals: LineTotal[];
    statements: {
      statement_ref: string | null;
      period_start: string | null;
      period_end: string | null;
      /** True if the report does not state its period clearly. */
      period_is_from_rows: boolean;
      /** Converted rows without a day of their own. They belong to the period of the statement. */
      rows_without_date: number;
      /** Facts of the statement that are unreadable or contradict each other. They are not used. */
      unclear: string[];
      totals: LineTotal[];
      held_amount: string;
      /** With the held rows, so that a gap stays visible. */
      read_total: string;
      stated_total: string | null;
      difference: string | null;
      /** "not_possible" if the report states no clear total. That is not the same as passed. */
      balance: (typeof BALANCES)[number];
    }[];
    payouts: { payout_ref: string; paid_on: string | null; amount: string }[];
    /** Null means that nobody knows yet whether the item price includes VAT. Say so next to it. */
    orders: {
      orders: number; quantity: number; item_price: string; vat: string; item_price_includes_vat: null;
    } | null;
  };
  /** In none of the converted totals. Show it next to them, with the reasons. */
  held_for_review: {
    rows: number;
    amount: string;
    reasons: { reason: (typeof HELD_REASONS)[number]; detail: string; rows: number; amount: string }[];
    /** The marketplace's own labels that this app does not know, most frequent first. */
    unknown_labels: { label: string | null; rows: number; amount: string }[];
    /** The first 100. `rows` has the full number. */
    items: {
      file_id: string; sheet: string | null; row_number: number; reason: (typeof HELD_REASONS)[number];
      detail: string; label: string | null; order_ref: string | null; amount: string | null;
    }[];
  };
  /** Questions that only a real export can answer. They do not stop anything. */
  to_check_on_a_live_export: { code: (typeof LIVE_CHECKS)[number]; detail: string }[];
}

/** Shown and not kept. */
export interface Validation extends Reading {
  upload: Upload;
  /** By file. If there is one, the upload has ended and there are no figures. */
  problems: Record<string, { code: (typeof REPORT_PROBLEMS)[number]; detail: string }>;
}

/** Earlier imports that would no longer count, because this upload has the same statements or orders. */
export interface Replaces {
  statements: { statement_ref: string; lines: number; total: string }[];
  order_lines: number;
}

export interface SheetColumns {
  file_id: string;
  sheet: string | null;
  headers: string[];
}

export interface Preview extends Validation {
  /** Send it with Confirm. Null if the upload has ended. */
  preview_fingerprint: string | null;
  replaces: Replaces;
  dropped_columns: SheetColumns[];
  /** Only sheets that lack a column. Rows that need it are held for review. */
  missing_columns: SheetColumns[];
  /** Nothing of these is saved. One with a report type can be saved with an upload of its own. */
  unused_sheets: { file_id: string; sheet: string | null; report_type: ReportType | null }[];
}

/** What was saved, as it was at that moment. */
export interface ImportResult extends Reading {
  upload: Upload;
  confirmed_at: string;
  replaced: Replaces;
}

export const DEDUCTIONS = [
  "commission", "fulfilment", "storage", "advertising", "other_fees", "vat_on_fees", "refunds", "adjustments", "reserve",
] as const;
export type DeductionKey = (typeof DEDUCTIONS)[number];
export type Balance = (typeof BALANCES)[number];
export const HEALTH_STATES = ["empty", "discrepancy", "held_rows", "cannot_check", "matched"] as const;
export const NOT_COUNTED = ["same_money", "payout_list", "orders", "no_statement"] as const;

export interface AnalyticsAmount {
  amount: DecimalString;
  /** Null if no statement ended in the earlier range. */
  previous: DecimalString | null;
  change_percent: string | null;
  status: DataStatus;
}

/** Everything that ended on one day, or in one month. */
export interface AnalyticsPoint {
  from: string;
  to: string;
  statements: number;
  gross_sales: DecimalString;
  net_payout: DecimalString;
  /** In no other figure. */
  held_amount: DecimalString;
  held_rows: number;
  converted_rows: number;
  fee_drag_percent: string | null;
  held_percent: string | null;
  vat_on_sales: DecimalString;
  vat_on_fees: DecimalString;
  lines_without_vat_facts: number;
  balance: Balance;
}

export interface AnalyticsStatement {
  /** Null for rows that belong to no statement. */
  id: string | null;
  upload_id: string;
  statement_ref: string | null;
  marketplace: (typeof SELLER_MARKETPLACES)[number];
  account: string;
  report_type: ReportType;
  period_start: string | null;
  ended_on: string;
  is_counted: boolean;
  not_counted: (typeof NOT_COUNTED)[number] | null;
  gross_sales: DecimalString;
  net_payout: DecimalString;
  stated_payout: DecimalString | null;
  difference: DecimalString | null;
  held_amount: DecimalString;
  held_rows: number;
  converted_rows: number;
  /** Against the total in the report itself, Noon's list of payouts, and the bank. */
  balance: Balance;
  payout_list: Balance;
  bank: Balance;
  deductions: Partial<Record<DeductionKey, DecimalString>>;
}

export interface Analytics {
  period: { from: string; to: string };
  previous_period: { from: string; to: string };
  marketplace: Marketplace;
  health: {
    state: (typeof HEALTH_STATES)[number];
    statements: number;
    balances: Record<Balance, number>;
    held_rows: number;
    uploads_waiting: number;
    last_saved_at: string | null;
  };
  figures: {
    gross_sales: AnalyticsAmount;
    net_payout: AnalyticsAmount;
    fee_drag: { percent: string | null; previous: string | null; status: DataStatus };
    vat: {
      on_sales: DecimalString;
      on_fees: DecimalString;
      sales_without_vat_facts: DecimalString;
      fees_without_vat_facts: DecimalString;
      lines_without_vat_facts: number;
      status: DataStatus;
    };
    held: {
      rows: number;
      rows_read: number;
      percent: string | null;
      previous: string | null;
      amount: DecimalString;
      rows_without_amount: number;
      status: DataStatus;
    };
  };
  points: AnalyticsPoint[];
  points_are_months: boolean;
  /** An amount above zero lowers the payout. */
  deductions: { key: DeductionKey; amount: DecimalString; percent_of_sales: string | null }[];
  /** Gross sales + this - all deductions = net payout. */
  vat_on_sales_in_payout: DecimalString;
  /** Newest first. Can be shorter than `statements_total`. */
  statements: AnalyticsStatement[];
  statements_total: number;
  /** The latest statement in any range. */
  latest_statement_on: string | null;
}
