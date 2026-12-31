import type { DecimalString } from "./money";
import type { Period } from "./period";
import type {
  ARRIVALS, CHECK_OUTCOMES,
  BALANCES, BRIDGE_STEPS, CLASSIFICATIONS, COLUMN_LOOKS, COST_STATES, CURRENCIES_FOUND, DATA_STATUSES, DECISION_FATES, DEDUCTIONS, EXPECTED_FROM, FIGURE_REASONS, FILE_NOTES,
  FILE_PROBLEMS, FLAG_KINDS, FLAG_TARGETS, HEALTH_STATES, HELD_REASONS, HELD_ROW_ACTIONS, INVOICE_STATES, LINE_TYPES, LIVE_CHECKS, MATCH_REASONS,
  NOT_COUNTED, ORDER_MATCHES, ORDER_STAGES, ORDER_STEPS, PAYOUT_ORIGINS, PAYOUT_STATES, REPORT_PROBLEMS, REPORT_TYPES, SELLER_MARKETPLACES,
  SIDE_KINDS, SIDE_STATES, STAGE_REASONS, UPLOAD_FILE_TYPES, UPLOAD_NEEDS, UPLOAD_STATES,
} from "./codes";

/** A code of a newer server than this page. contract.ts puts it in place of the code, and logs it. */
export type Unknown = "unknown";
export type SellerMarketplace = (typeof SELLER_MARKETPLACES)[number];

/** Wire types. Field names are snake_case to match Pydantic models. */

export type Marketplace = "all" | "amazon_ae" | "noon";
export const MARKETPLACE_LABEL: Record<Marketplace, string> = {
  all: "all marketplaces", amazon_ae: "Amazon.ae", noon: "Noon",
};

/** An ISO 4217 code, such as "AED". Amounts of two currencies are never added up. */
export type CurrencyCode = string;

/** What the saved uploads and expenses are in. */
export interface Currencies {
  /** What a page shows if it does not ask for another one. */
  current: CurrencyCode;
  /** The current one first. Empty before the first upload. */
  saved: { currency: CurrencyCode; reports: number; expenses: number }[];
}

/** What the files say about their currency. */
export interface CurrencyFound {
  found: (typeof CURRENCIES_FOUND)[number] | Unknown;
  codes: CurrencyCode[];
  /** To fill in the question with. Never used without the person's word. */
  suggested: CurrencyCode | null;
  /** As printed. Only shown. */
  note: string | null;
  is_unread: boolean;
}

/** Provenance of a figure, or the state of a record. */
export type DataStatus = (typeof DATA_STATUSES)[number];

/** The truth is not known more closely. Both ends are the same for an exact figure. */
export interface Between {
  lowest: DecimalString;
  highest: DecimalString;
}
export interface Figure extends Between {
  /** Null while only the range is known. Never fill it with one of the ends or with something between them. */
  amount: DecimalString | null;
}

export type FigureReason = (typeof FIGURE_REASONS)[number];
export interface Metric extends Figure {
  status: DataStatus;
  /** Every reason why it is not "matched". */
  reasons: FigureReason[];
}

export interface OverviewPoint extends Period {
  sales: Between;
  marketplace_costs: Between;
  contribution: Between;
  status: DataStatus;
}

export type BridgeKey = (typeof BRIDGE_STEPS)[number] | Unknown;
export interface BridgeStep extends Figure {
  key: BridgeKey;
}

export interface OverviewResponse {
  /** Of every amount here. */
  currency: CurrencyCode;
  is_sample: boolean;
  period: Period;
  marketplace: Marketplace;
  statements: number;
  latest_statement_on: string | null;
  lines_without_vat_facts: number;
  held_rows: number;
  net_sales_ex_vat: Metric;
  /** Above zero is a cost. */
  marketplace_costs: Metric;
  /** Before product costs and expenses. Never call it a profit. */
  contribution_after_marketplace_costs: Metric;
  expected_payout: Metric;
  points: OverviewPoint[];
  points_are_months: boolean;
  payout_bridge: BridgeStep[];
}

export type FlagKind = (typeof FLAG_KINDS)[number] | Unknown;
export type FlagTarget = (typeof FLAG_TARGETS)[number];
export interface AdvisorFlag {
  kind: FlagKind;
  /** Only of a header check. */
  check: (typeof LIVE_CHECKS)[number] | null;
  status: DataStatus;
  count: number;
  /** Rows without a readable amount, amounts that a member typed, or items without a product. */
  other_count: number;
  amount: DecimalString | null;
  names: string[];
  target: FlagTarget | null;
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
  currency: CurrencyCode;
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
  /** Of every entry and total here. */
  currency: CurrencyCode;
  expenses: Expense[];
  totals: ExpenseTotals;
}

export type Role = "owner" | "accountant" | "viewer";

/** Someone in this workspace. The email is null when it cannot be read right now. */
export interface TeamMember {
  user_id: string;
  email: string | null;
  role: Organization["role"];
  added_at: string;
  /** True for someone who never opened a link to choose a password. */
  pending: boolean;
}

/** What the person got by email: a link to choose a password, or a notice if they have an account. Null if nothing is sent. */
export type AddedMember = TeamMember & { invitation: "link" | "notice" | "not_sent" | null };

/** The password is saved in any case. `me` is null if the person must sign in with it themselves. */
export interface PasswordSaved {
  me: Me | null;
  other_devices_signed_out: boolean;
}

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

export type UploadFileType = (typeof UPLOAD_FILE_TYPES)[number];

/** An upload only moves forward. The last four are final. */
export type UploadState = (typeof UPLOAD_STATES)[number] | Unknown;

/** The server never learns the file's name, because it can hold a person's name. */
export interface UploadFile {
  id: string;
  file_type: UploadFileType | Unknown;
  size_bytes: number;
  sha256: string;
  created_at: string;
  raw_expires_at: string;
  /** When the file store confirmed the deletion. Null means that the raw file may still exist. */
  raw_deleted_at: string | null;
  /** Why nothing of this file is used, while the rest of the upload goes on. */
  refused_code: (typeof FILE_PROBLEMS)[number] | (typeof REPORT_PROBLEMS)[number] | Unknown | null;
}

export interface Upload {
  id: string;
  /** Takes files only while it is "uploaded". */
  state: UploadState;
  failure_code: string | null;
  /** Known once the report was identified. */
  report_type: ReportType | null;
  /** Known from then on too. */
  marketplace_account_id: string | null;
  created_at: string;
  /** Of all its amounts. Null before Identify, and for a report without amounts. */
  currency: CurrencyCode | null;
  /** What the files name. Another one than `currency` if a member corrected it. */
  currency_found: CurrencyCode | null;
  /** What the files say, as printed. */
  currency_note: string | null;
  /** Some of that names no currency. */
  currency_note_is_unread: boolean;
  files: UploadFile[];
}

/** What clearing the history would delete, or did delete. */
export interface SavedHistory {
  /** Null for the whole workspace. */
  marketplace_account_id: string | null;
  /** Every one that has ended, also those that were cancelled or refused. */
  uploads: number;
  saved_reports: number;
  /** Made by hand about held rows. */
  decisions: number;
  confirmed_payouts: number;
}

export interface UploadList {
  uploads: Upload[];
  limits: { max_file_bytes: number; max_files: number; file_types: UploadFileType[] };
}

/** Why a file was refused. `detail` is the sentence to show. */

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
  problem: { code: (typeof FILE_PROBLEMS)[number] | Unknown; detail: string } | null;
  encoding: "utf-8" | "utf-16" | null;
  delimiter: "," | ";" | "\t" | "|" | null;
  sheets: InspectedSheet[];
}

/** The server shows `files` once and does not keep it. */
export interface Inspection {
  upload: Upload;
  files: InspectedFile[];
}

export interface MarketplaceAccount {
  id: string;
  marketplace: (typeof SELLER_MARKETPLACES)[number];
  display_name: string;
}

export type ReportType = (typeof REPORT_TYPES)[number] | Unknown;

export interface ReportColumn {
  /** Counted from 1. */
  number: number;
  header: string;
  looks_like: (typeof COLUMN_LOOKS)[number] | Unknown | null;
  /** Null for a column that is dropped. */
  field: string | null;
  /** A guess for a sheet that is not used. Nothing is read this way before a person agrees. */
  suggested: string | null;
}

export interface ReportSheet {
  /** Counted from 1. */
  number: number;
  /** Rows with something in them. */
  rows: number;
  /** What an unknown sheet may be. */
  suggested_report: ReportType | null;
  name: string | null;
  is_hidden: boolean;
  report_type: ReportType | null;
  /** False for a sheet that is not the chosen report. Say so, because nothing of it is imported. */
  is_used: boolean;
  header_row: number | null;
  /** Of a sheet that is used, and of every sheet while `needs` is "columns". */
  columns: ReportColumn[];
  /** Checks that need one of these are left out. The upload goes on. */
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
  /** What the amounts are read in. Nothing is saved before the person confirms it. */
  currency: CurrencyCode | null;
  currency_found: CurrencyFound | null;
  /** If set, nothing was settled yet. Then ask the person, and send the answer with Identify again. */
  needs: (typeof UPLOAD_NEEDS)[number] | Unknown | null;
  files: {
    file_id: string;
    problem: { code: (typeof REPORT_PROBLEMS)[number] | Unknown; detail: string } | null;
    sheets: ReportSheet[];
    /** All reports that Identify saw in the file. Map repeats only the one of this upload. */
    reports: ReportType[];
  }[];
}

export interface LineTotal {
  line_type: (typeof LINE_TYPES)[number] | Unknown;
  lines: number;
  amount: string;
}

/** What the rows of an upload say: what was converted, and what is held for review. None of these amounts is a profit. */
export interface SideTotal {
  kind: SideKind;
  state: SideState;
  rows: number;
  amount: DecimalString;
  rows_without_amount: number;
}
export type SideKind = (typeof SIDE_KINDS)[number] | Unknown;
export type SideState = (typeof SIDE_STATES)[number];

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
      orders: number; quantity: number; item_price: string; without_price: number; discount: string | null; vat: string; item_price_includes_vat: null;
    } | null;
    /** Lists such as returns, refunds, reserves and tax invoices. Their amounts are in no other total. */
    side_records: SideTotal[];
    /** Products of a cost list. A cost is no money of a statement. */
    costs: { products: number } | null;
    /** The marketplace's own labels of the lines of type "unmapped", most frequent first. */
    unmapped_labels: { label: string | null; rows: number; amount: DecimalString }[];
  };
  /** What was odd about a file without stopping it. */
  file_notes: { file_id: string; code: (typeof FILE_NOTES)[number] | Unknown; detail: string }[];
  /** In none of the converted totals. Show it next to them, with the reasons. */
  held_for_review: {
    rows: number;
    amount: string;
    reasons: { reason: (typeof HELD_REASONS)[number] | Unknown; detail: string; rows: number; amount: string }[];
    /** The first 100. `rows` has the full number. */
    items: HeldRow[];
  };
  /** Questions that only a real export can answer. They do not stop anything. */
  to_check_on_a_live_export: { code: (typeof LIVE_CHECKS)[number] | Unknown; detail: string }[];
}

export type HeldReason = (typeof HELD_REASONS)[number] | Unknown;
/** What a member can do about a held row. */
export type HeldRowAction = (typeof HELD_ROW_ACTIONS)[number] | Unknown;

export interface HeldRow {
  file_id: string;
  sheet_number: number;
  sheet: string | null;
  row_number: number;
  reason: HeldReason;
  detail: string;
  label: string | null;
  order_ref: string | null;
  posted_on: string | null;
  amount: DecimalString | null;
  action: HeldRowAction;
}

/** Shown and not kept. */
export interface Validation extends Reading {
  upload: Upload;
  /** By file. The upload goes on with the other files. */
  problems: Record<string, { code: (typeof REPORT_PROBLEMS)[number] | Unknown; detail: string }>;
}

/** Earlier imports that would no longer count, because this upload has the same statements or orders. */
export interface Replaces {
  /** Each total is in the currency of its own upload. */
  statements: { statement_ref: string; lines: number; total: string; currency: CurrencyCode | null }[];
  order_lines: number;
  side_records: number;
}

export type Classification = (typeof CLASSIFICATIONS)[number] | Unknown;

/** What one reading of a file came to. */
export interface RebuildSide {
  converted_rows: number;
  converted_amount: DecimalString;
  /** Held, without a decision. */
  waiting_rows: number;
  waiting_amount: DecimalString;
  manual_rows: number;
  manual_amount: DecimalString;
}

/** The same file was saved before, and this reading takes its place. */
export interface Rebuild {
  replaced_uploads: string[];
  /** Of the earlier reading. With two of them, its amounts are not to be shown as one sum. */
  prior_currencies: CurrencyCode[];
  prior: RebuildSide;
  rebuilt: RebuildSide;
  /** Then the server saves it only if the person asks for that. */
  changes_nothing: boolean;
}

/** An earlier decision of a member, next to what the app now reads. */
export interface DecisionReview {
  decision_id: string;
  fate: (typeof DECISION_FATES)[number] | Unknown;
  /** True if the new reading counts instead of the decision. */
  follows_report: boolean;
  statement_ref: string;
  row_number: number;
  label: string | null;
  order_ref: string | null;
  kind: "classification" | "adjustment";
  classification: Classification;
  amount: DecimalString;
  /** No classification means that the row is still held, but its amount can be read now. */
  report: { classification: Classification | null; amount: DecimalString }[];
}

export interface HeldRowState {
  id: string;
  file_id: string;
  sheet_number: number;
  row_number: number;
  statement_ref: string | null;
  reason: HeldReason;
  detail: string;
  label: string | null;
  order_ref: string | null;
  posted_on: string | null;
  amount: DecimalString | null;
  action: HeldRowAction;
  choices: Classification[];
  /** Null while the row waits. */
  decision: {
    kind: "classification" | "adjustment";
    classification: Classification;
    amount: DecimalString;
    decided_at: string;
    is_carried: boolean;
  } | null;
}

/** The held rows of a saved upload as they are now. */
export interface HeldRows {
  /** False once a newer import replaced this one. */
  can_change: boolean;
  waiting: number;
  decided: number;
  /** Those that wait come first. */
  rows: HeldRowState[];
}

export interface SheetColumns {
  file_id: string;
  sheet: string | null;
  headers: string[];
}

export interface Preview extends Validation {
  /** Of every amount here. Confirm sends it back. Null for a report without amounts. */
  currency: CurrencyCode | null;
  /** Send it with Confirm. Null if the upload has ended, or if a period is needed first. */
  preview_fingerprint: string | null;
  /** Rows were converted, and none has a date. Ask for the preview again with a period. */
  needs_period: boolean;
  /** The person asked to replace what was saved, so a rebuild without changes can be saved too. */
  can_repeat: boolean;
  replaces: Replaces;
  /** Null unless one of the files was saved before. */
  rebuild: Rebuild | null;
  decisions: DecisionReview[];
  dropped_columns: SheetColumns[];
  /** Only sheets that lack a column. Checks that need it are left out. */
  missing_columns: SheetColumns[];
  /** Nothing of these is saved. One with a report type can be saved with an upload of its own. */
  unused_sheets: UnusedSheet[];
  /** The seller numbers in the files and in the saved reports. If they differ, Confirm needs `otherSeller`. */
  seller: { found: string[]; known: string[]; is_other: boolean };
}

export interface UnusedSheet {
  file_id: string;
  sheet_number: number;
  sheet: string | null;
  rows: number;
  report_type: ReportType | null;
}

/** What the person says about one sheet with Identify. */
export interface SheetChoice {
  file_id: string;
  sheet_number: number;
  is_used: boolean;
  /** The field of each column, by its number. Null means that the server finds out by itself. */
  columns: Record<string, string> | null;
}

/** What the person says about a held row or an unknown label before it is saved. */
export interface RowDecision {
  file_id: string;
  sheet_number: number;
  row_number: number;
  classification: Classification;
  amount: DecimalString | null;
}
export interface LabelDecision {
  label: string;
  classification: Classification;
}
export interface ConfirmChoices {
  /** As the person confirmed it, next to the button. */
  currency?: CurrencyCode;
  /** Decisions in conflict that the member gives up for the new reading. */
  useReport?: string[];
  rows?: RowDecision[];
  labels?: LabelDecision[];
  /** Saves a rebuild that changes nothing. */
  rebuildAnyway?: boolean;
  /** The files name another seller than the saved ones, and they belong to this account all the same. */
  otherSeller?: boolean;
}

/** What was saved, as it was at that moment. */
export interface ImportResult extends Reading {
  upload: Upload;
  confirmed_at: string;
  replaced: Replaces;
  rebuild: Rebuild | null;
  decisions: DecisionReview[];
}

export type DeductionKey = (typeof DEDUCTIONS)[number] | Unknown;
export type Balance = (typeof BALANCES)[number];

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
  not_counted: (typeof NOT_COUNTED)[number] | Unknown | null;
  gross_sales: DecimalString;
  net_payout: DecimalString;
  stated_payout: DecimalString | null;
  difference: DecimalString | null;
  held_amount: DecimalString;
  held_rows: number;
  /** With the rows that a member decided. */
  converted_rows: number;
  manual_rows: number;
  manual_amount: DecimalString;
  /** Typed by a member, so it is in the payout and in no check. */
  typed_amount: DecimalString;
  is_rebuilt: boolean;
  /** Against the total in the report itself, Noon's list of payouts, and the bank. */
  balance: Balance;
  payout_list: Balance;
  bank: Balance;
  /** Null if no member confirmed one. */
  bank_amount: DecimalString | null;
  deductions: Partial<Record<DeductionKey, DecimalString>>;
}

export interface Analytics {
  /** Of every amount here. */
  currency: CurrencyCode;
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
      /** What the two could be, if each unknown amount has no VAT in it or the standard rate. */
      on_sales_lowest: DecimalString;
      on_sales_highest: DecimalString;
      on_fees_lowest: DecimalString;
      on_fees_highest: DecimalString;
      /** VAT on sales that the marketplace kept. It says nothing about what it paid on. */
      withheld: DecimalString;
      status: DataStatus;
      /** What uploaded tax invoices for fees state. It says nothing about what was paid to the tax authority. */
      invoiced: {
        state: (typeof INVOICE_STATES)[number] | Unknown;
        invoices: number;
        /** Null without an invoice. */
        vat: DecimalString | null;
        /** Null if the statements do not show the VAT in fees in full. */
        difference: DecimalString | null;
      };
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
    /** What members decided about held rows. It is part of the figures above. */
    by_hand: {
      rows: number;
      amount: DecimalString;
      typed_rows: number;
      typed_amount: DecimalString;
      rebuilt_statements: number;
    };
    /** Only what a member confirmed. Nothing is read from a bank. */
    bank: {
      confirmed_statements: number;
      statements: number;
      amount: DecimalString | null;
      difference: DecimalString | null;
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

export type OrderStage = (typeof ORDER_STAGES)[number] | Unknown;
export type OrderMatch = (typeof ORDER_MATCHES)[number] | Unknown;
export type OrderStep = (typeof ORDER_STEPS)[number] | Unknown;

/** One product of one order. */
export interface OrderItem {
  marketplace: SellerMarketplace;
  account_id: string;
  account: string;
  order_ref: string;
  /** Null if no report names the product. */
  sku: string | null;
  /** The marketplace's own product number. */
  other_sku: string | null;
  quantity: number | null;
  sold_on: string | null;
  last_posted_on: string | null;
  stage: OrderStage;
  stage_reason: (typeof STAGE_REASONS)[number] | null;
  is_partly_refunded: boolean;
  match: OrderMatch;
  match_reasons: (typeof MATCH_REASONS)[number][];
  /** As the orders report prints it, before fees. Null without one. */
  order_price: DecimalString | null;
  /** On statements that end in the range, and on all saved ones. */
  net_in_range: DecimalString;
  net_total: DecimalString;
  refund_total: DecimalString;
  /** On lists of refunds that wait. In no other figure. */
  refund_requested: DecimalString;
  /** In no other figure. */
  held_rows: number;
  held_amount: DecimalString;
  manual_rows: number;
  is_rebuilt: boolean;
  /** A decision of a member stands in for what the app now reads. */
  has_conflict: boolean;
  statements: { id: string; statement_ref: string; is_in_range: boolean }[];
}

/** For the whole range. The filters of the list do not change it. */
export interface OrderStrip {
  /** The same as on the Analytics page: `net_in_range` of all stages, and `without_order`. */
  net_payout: DecimalString;
  stages: {
    stage: OrderStage;
    items: number;
    net_in_range: DecimalString;
    /** Of items that are on no statement. */
    order_price: DecimalString;
    refund_total: DecimalString;
    refund_requested: DecimalString;
  }[];
  /** Lines that name no order, such as storage, advertising and reserves. */
  without_order: DecimalString;
  /** What reserves took from the payouts of the range, less what they gave back. Part of `without_order`. */
  reserve_held: DecimalString;
  matches: { match: OrderMatch; items: number; needs_orders_export: number; net_in_range: DecimalString }[];
  /** They repeat what statements say, so they are in no other figure. */
  lists: SideTotal[];
}

export interface OrderPage {
  /** Of every amount here. */
  currency: CurrencyCode;
  period: { from: string; to: string };
  marketplace: Marketplace;
  strip: OrderStrip;
  items: OrderItem[];
  /** That fit the filters. */
  total: number;
  offset: number;
}

export interface OrderItemDetail extends OrderItem {
  /** How each step changes the payout, and the part of it that a member decided. */
  steps: { step: OrderStep; amount: DecimalString; manual_amount: DecimalString }[];
  /** Null means that no report says it. */
  charged: {
    source: "statement" | "orders_export";
    products: DecimalString;
    shipping: DecimalString | null;
    vat: DecimalString | null;
    seller_discounts: DecimalString | null;
    marketplace_paid: DecimalString;
    buyer_paid: DecimalString | null;
  } | null;
}

export interface OrderDetail {
  currency: CurrencyCode;
  marketplace: SellerMarketplace;
  account: string;
  order_ref: string;
  items: OrderItemDetail[];
  statements: {
    id: string;
    statement_ref: string;
    period_start: string | null;
    ended_on: string;
    /** What it pays for this order. */
    amount: DecimalString;
    balance: Balance;
    bank: Balance;
    is_bank_confirmed: boolean;
    is_rebuilt: boolean;
  }[];
  records: {
    kind: SideKind;
    state: SideState;
    status_text: string | null;
    record_ref: string | null;
    sku: string | null;
    label: string | null;
    happened_on: string;
    amount: DecimalString | null;
  }[];
  held_rows: {
    upload_id: string;
    reason: (typeof HELD_REASONS)[number] | Unknown;
    detail: string;
    label: string | null;
    sku: string | null;
    amount: DecimalString | null;
    decision: Classification | null;
    decided_amount: DecimalString | null;
    is_adjustment: boolean;
  }[];
}

export type PayoutState = (typeof PAYOUT_STATES)[number] | Unknown;

export interface Payout {
  account_id: string;
  account: string;
  marketplace: SellerMarketplace;
  payout_ref: string;
  /** `list` stands only on Noon's list of payouts, and another report can hold the same money. */
  origin: (typeof PAYOUT_ORIGINS)[number] | Unknown;
  upload_id: string;
  period_start: string | null;
  ended_on: string;
  paid_on: string | null;
  /** The sum of the rows. Null if no statement is saved. */
  net_payout: DecimalString | null;
  stated: DecimalString | null;
  listed: DecimalString | null;
  expected: DecimalString;
  expected_from: (typeof EXPECTED_FROM)[number] | Unknown;
  /** The rows against the total that the reports state. */
  report_check: Balance;
  report_difference: DecimalString | null;
  held_rows: number;
  held_amount: DecimalString;
  reserve_held: DecimalString;
  reserve_released: DecimalString;
  state: PayoutState;
  confirmation: {
    bank_amount: DecimalString;
    received_on: string;
    confirmed_at: string;
    /** To what is expected now. */
    difference: DecimalString;
  } | null;
  taken_back: { bank_amount: DecimalString; received_on: string; confirmed_at: string; taken_back_at: string }[];
}

export interface PayoutPage {
  /** Of every amount here. */
  currency: CurrencyCode;
  period: Period;
  marketplace: Marketplace;
  /** Without the payouts that only stand on Noon's list. */
  totals: {
    expected: DecimalString;
    payouts: number;
    confirmed: number;
    received: DecimalString | null;
    difference: DecimalString | null;
    waiting: number;
    waiting_amount: DecimalString;
    listed_only: number;
    listed_only_amount: DecimalString;
    reserve_held: DecimalString;
    reserve_released: DecimalString;
  };
  payouts: Payout[];
  /** Rows of reserve and payout schedules. In no total. */
  planned: {
    account: string;
    marketplace: SellerMarketplace;
    kind: "reserve" | "payout";
    state: (typeof SIDE_STATES)[number] | Unknown;
    status_text: string | null;
    record_ref: string | null;
    happened_on: string;
    amount: DecimalString | null;
  }[];
  planned_total: number;
  latest_statement_on: string | null;
}

export interface FeesPage {
  /** Of every amount here. */
  currency: CurrencyCode;
  period: Period;
  marketplace: Marketplace;
  status: DataStatus;
  statements: number;
  held_rows: number;
  gross_sales: DecimalString;
  /** The same as in the fee drag of the Analytics page. */
  fees: DecimalString;
  fees_percent: string | null;
  charged: DecimalString;
  given_back: DecimalString;
  vat_on_fees: DecimalString;
  refunds: DecimalString;
  refunds_percent: string | null;
  groups: { key: DeductionKey; amount: DecimalString; percent_of_sales: string | null }[];
  names: {
    group: DeductionKey;
    marketplace: SellerMarketplace;
    /** As the statement prints it. Null for rows that a member explained. */
    name: string | null;
    is_by_hand: boolean;
    lines: number;
    charged: DecimalString;
    given_back: DecimalString;
    amount: DecimalString;
  }[];
  points: (Period & {
    groups: Partial<Record<DeductionKey, DecimalString>>;
    refunds: DecimalString;
    percent_of_sales: string | null;
  })[];
  points_are_months: boolean;
  refunded_products: {
    /** Null for refunds that name no order. */
    marketplace: SellerMarketplace | null;
    account: string | null;
    sku: string | null;
    items: number;
    sold: DecimalString;
    refunded: DecimalString;
    fees_given_back: DecimalString;
    percent_of_sales: string | null;
  }[];
  refunded_products_total: number;
  unusual: {
    account_id: string;
    marketplace: SellerMarketplace;
    account: string;
    order_ref: string;
    sku: string;
    sold: DecimalString;
    charged: DecimalString;
    percent: string | null;
    usual_percent: string | null;
    compared_items: number;
    /** Above zero: more than usual. */
    difference: DecimalString;
  }[];
  unusual_total: number;
  unusual_above: DecimalString;
  compared_items: number;
  latest_statement_on: string | null;
}

export type CostState = (typeof COST_STATES)[number] | Unknown;
export interface ProductCost {
  id: string;
  unit_cost: DecimalString;
  effective_from: string;
}
export interface ProductCode {
  account_id: string;
  account: string;
  marketplace: SellerMarketplace;
  sku: string;
}
export interface Product {
  /** Null until a cost is saved or codes are joined. */
  id: string | null;
  listings: ProductCode[];
  /** One product of one order each, with a sale in the range. */
  sold_items: number;
  /** Null if no orders export states any of them. */
  units: number | null;
  items_without_quantity: number;
  items_without_cost: number;
  /** Sales in the range whose units, and so whose cost, count on an earlier statement. */
  items_counted_earlier: number;
  net_sales: Figure;
  contribution: Figure;
  product_costs: DecimalString;
  /** Null unless every sold item has a cost and a quantity. Before expenses, so never call it a profit. */
  contribution_after_product_costs: Figure | null;
  cost_state: CostState;
  /** The newest first. */
  costs: ProductCost[];
  /** The same code in another shop. Only a suggestion. */
  same_code_as: ProductCode | null;
}
export interface ProductPage {
  /** Of every amount here. */
  currency: CurrencyCode;
  period: Period;
  marketplace: Marketplace;
  statements: number;
  totals: {
    products_sold: number;
    contribution: Figure;
    /** The part of it that names no product. */
    not_by_product: Figure;
    product_costs: DecimalString;
    contribution_after_product_costs: Figure | null;
    items_without_product: number;
    items_without_cost: number;
    items_without_quantity: number;
    items_counted_earlier: number;
    products_without_cost: number;
  };
  products: Product[];
  products_total: number;
  can_change: boolean;
  latest_statement_on: string | null;
}

export type CheckOutcome = (typeof CHECK_OUTCOMES)[number];
/** Do the statements, the statement of account, invoices, bank, orders and stock payments say the same? */
export interface Reconciliation {
  /** Of every amount here. */
  currency: CurrencyCode;
  period: Period;
  marketplace: Marketplace;
  state: "empty" | "differs" | "incomplete" | "matches";
  problems: number;
  statements: {
    account_id: string; account: string; statement_ref: string; ended_on: string;
    /** False if only the statement of account has it. */
    is_saved: boolean;
    read: DecimalString | null; stated: DecimalString | null; difference: DecimalString | null; held_rows: number;
    /** Fees with their VAT, less credits. */
    charged: DecimalString | null; invoiced: DecimalString | null; invoice_difference: DecimalString | null;
    payout: CheckOutcome; invoices: CheckOutcome;
  }[];
  payouts: {
    account_id: string; account: string; statement_ref: string | null; bank_ref: string | null;
    amount: DecimalString; day: string; is_sent: boolean; state: (typeof ARRIVALS)[number] | Unknown;
    received: DecimalString | null; received_on: string | null;
    /** The bank statement has no such number, but one deposit of just this amount. */
    by_amount: boolean;
  }[];
  arrived: number;
  arrived_amount: DecimalString;
  not_due: number;
  not_due_amount: DecimalString;
  /** The last day that a saved bank statement covers. */
  bank_until: string | null;
  balances: {
    account_id: string; account: string; opening: DecimalString | null; closing: DecimalString | null;
    calculated: DecimalString | null; difference: DecimalString | null; outcome: CheckOutcome;
  }[];
  orders: {
    delivered: number; on_statements: number; not_yet: number; missing: number;
    items: { account: string; order_ref: string; item_ref: string | null; delivered_on: string }[];
    outcome: CheckOutcome;
  } | null;
  stock: {
    payments: number; amount: DecimalString; on_statements: number; amount_on_statements: DecimalString;
    difference: DecimalString; units_lost: number | null; units_found: number | null; outcome: CheckOutcome;
  } | null;
}
