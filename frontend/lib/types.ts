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
