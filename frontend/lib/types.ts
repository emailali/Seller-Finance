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
  ...FILE_PROBLEMS, "unknown_report", "already_processed", "missing_columns", "repeated_columns",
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
