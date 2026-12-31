import { ApiError, type UploadsApi } from "./api";
import { formatDate } from "./period";
import { REPORT_FIELDS, type FILE_PROBLEMS, type IGNORED_REASONS, type REPORT_PROBLEMS } from "./codes";
import type {
  HeldReason, Identification, ImportResult, LineTotal, MarketplaceAccount, Preview, ReportType, SheetChoice, SideKind, SideState, Upload, UploadFileType,
  UploadList, UploadState, CurrencyCode,
} from "./types";

/** The marketplace is null if a report can be of either. */
export const REPORT: Record<ReportType, { title: string; marketplace: MarketplaceAccount["marketplace"] | null }> = {
  amazon_ae_settlement_v2: { title: "Amazon.ae settlement report (V2)", marketplace: "amazon_ae" },
  amazon_ae_all_orders: { title: "Amazon.ae all orders report", marketplace: "amazon_ae" },
  noon_statement_detail: { title: "Noon statement detail report", marketplace: "noon" },
  noon_transactions: { title: "Noon transactions export", marketplace: "noon" },
  noon_statement_report: { title: "Noon statement report", marketplace: "noon" },
  noon_payout_summary: { title: "Noon payout summary", marketplace: "noon" },
  settlement_overview: { title: "Settlement overview (one row for each settlement)", marketplace: null },
  noon_orders: { title: "Noon orders export", marketplace: "noon" },
  amazon_fba_returns: { title: "Amazon FBA customer returns", marketplace: "amazon_ae" },
  amazon_fba_reimbursements: { title: "Amazon FBA reimbursements", marketplace: "amazon_ae" },
  refund_log: { title: "Refund or adjustment log", marketplace: null },
  payout_schedule: { title: "Payout or reserve schedule", marketplace: null },
  uae_fee_tax_invoice: { title: "Tax invoice for marketplace fees", marketplace: null },
  bank_statement: { title: "Bank statement", marketplace: null },
  noon_statement_of_account: { title: "Noon statement of account", marketplace: "noon" },
  noon_fee_documents: { title: "Noon invoices and credit notes", marketplace: "noon" },
  noon_stock_report: { title: "Noon stock reconciliation", marketplace: "noon" },
  product_costs: { title: "Product costs", marketplace: null },
  unknown: { title: "Report that this page does not know yet", marketplace: null },
};

export const LINE_LABEL: Record<LineTotal["line_type"], string> = {
  sale: "Sales", refund: "Refunds", fee: "Marketplace fees", vat: "VAT", reserve_held: "Reserve held back",
  reserve_released: "Reserve released", adjustment: "Adjustments",
  unmapped: "Not mapped yet", unknown: "Other lines",
};

export const SIDE_LABEL: Record<SideKind, string> = {
  return: "Returned items", refund: "Refunds", adjustment: "Adjustments", reimbursement: "Reimbursements",
  reserve: "Reserves", payout: "Payouts", fee_invoice: "Tax invoices for fees", bank_credit: "Money that arrived at the bank",
  statement_total: "Totals of the statements", balance: "Opening and closing balance", stock_count: "Counted stock",
  other: "Records of another kind", unknown: "Other records",
};
export const SIDE_STATE_LABEL: Record<SideState, string> = {
  pending: "Waiting", done: "Done", rejected: "Rejected", unknown: "Status not clear",
};

/** Why a row was left out on purpose. A newer server may have a reason, so an unknown one is shown as it is. */
const IGNORED: Record<(typeof IGNORED_REASONS)[number], string> = {
  statement_header: "statement headings", cancelled: "cancelled orders", not_shipped: "orders not shipped yet",
  already_imported: "already saved before", total_row: "total rows of the sheet", note_row: "notes around the table", repeated_header: "repeated column names", no_deposit: "bank rows that are no deposit", repeats_statement: "rows that repeat another one",
};
export const ignoredLabel = (reason: string) => IGNORED[reason as keyof typeof IGNORED] ?? reason.replaceAll("_", " ");

/** For the list of earlier uploads, which has only the code. A refusal itself comes with a full sentence. */
const FAILURE: Record<(typeof FILE_PROBLEMS)[number] | (typeof REPORT_PROBLEMS)[number], string> = {
  has_password: "a file has a password", has_macros: "a file has macros",
  unsafe_path: "a file is built in an unsafe way", expands_too_much: "a file becomes too large when opened",
  too_many_parts: "a file has too many parts", too_many_sheets: "a file has too many sheets",
  too_many_rows: "a file has too many rows", too_many_columns: "a file has too many columns",
  cell_too_long: "a cell is too long", too_complex: "a file is too complex", too_slow: "a file takes too long to open",
  not_text: "a file is not a CSV file",
  no_table: "a file has no table", broken_file: "a file is damaged", unknown_report: "no known report was found",
  already_processed: "this report was already saved", no_rows: "the report has no rows",
  other_report: "it is another report than the one in this upload",
  too_many_statements: "a file has too many statements",
};
export const failureLabel = (code: string | null) =>
  (code && FAILURE[code as keyof typeof FAILURE]) || "a file could not be used";

/** The same for one file that was set aside. "This report was already saved" and so on. */
export const refusalText = (code: string | null) => {
  const text = failureLabel(code);
  return `${text[0].toUpperCase()}${text.slice(1)}.`;
};

/** A few words for the badge of a held row. The server sends the full sentence. */
export const HELD_LABEL: Record<HeldReason, string> = {
  unknown_line_type: "Label not known", unreadable_amount: "Amount unreadable", unreadable_date: "Date unreadable",
  unreadable_reference: "Reference unreadable", missing_sku: "No product code", unsupported_currency: "Other currency",
  amounts_do_not_add_up: "Does not add up", conflicting_signs: "Signs disagree", conflicting_columns: "Columns disagree",
  conflicting_statement_facts: "Statement facts disagree", duplicate_payout: "Payout appears twice",
  period_already_imported: "Period already saved", other_marketplace: "Other marketplace", duplicate_row: "Appears twice", duplicate_reference: "Reference already counted",
  member_decision: "Set apart by you", broken_row: "Broken row", unknown: "Needs review",
};

interface Fields {
  fields: readonly string[];
  /** One of each group has to be there. */
  needed: readonly (readonly string[])[];
}
export const fieldsOf = (report: ReportType): Fields =>
  (REPORT_FIELDS as Partial<Record<ReportType, Fields>>)[report] ?? { fields: [], needed: [] };

const FIELD: Record<string, string> = {
  statement_ref: "Statement or settlement number", payout_ref: "Payout number", transaction_ref: "Transaction number",
  item_ref: "Order item number", period_start: "First day of the period", period_end: "Last day of the period",
  paid_on: "Payout date", statement_date: "Statement date", currency: "Currency", order_ref: "Order number",
  marketplace_sku: "Product code (SKU)", other_sku: "Second product code", line_type: "Type of transaction",
  amount_type: "Kind of amount", fee_name: "Description of the amount", posted_on: "Date", posted_at: "Date and time",
  ordered_on: "Order date", delivered_on: "Delivery date", returned_on: "Return date", happened_on: "Date",
  quantity: "Quantity", order_status: "Order status", amount: "Amount", vat_amount: "VAT", amount_ex_vat: "Amount without VAT",
  sale_amount: "Sale amount", refund_amount: "Refund amount", fee_referral: "Commission or referral fee",
  fee_fulfilment: "Fulfilment fee", fee_shipping: "Shipping fee", fee_payment: "Payment fee", fee_storage: "Storage fee",
  fee_advertising: "Advertising fee", fee_vat: "VAT on fees", fee_adjustment: "Fee adjustment", fee_total: "All fees together",
  shipping_credit: "Shipping credit", other_order_fee: "Other fee of the order", order_subsidy: "Subsidy of the order",
  non_order_fee: "Fee without an order", non_order_subsidy: "Subsidy without an order", price_adjustment: "Price adjustment",
  promotion_amount: "Promotion or rebate", reimbursement: "Reimbursement", other_amount: "Other amount",
  reserve_amount: "Reserve", net_amount: "Net amount of the row", payout_amount: "Payout amount", payout_status: "Payout status",
  stated_total: "Total of the statement", marketplace_name: "Marketplace", shipping_amount: "Shipping paid by the buyer",
  shipping_vat: "VAT on shipping", gift_wrap_amount: "Gift wrap", item_discount: "Discount on the item",
  shipping_discount: "Discount on shipping", record_ref: "Reference", record_kind: "Kind of record", record_status: "Status",
  awb_ref: "Shipment number (AWB)", shipped_on: "Shipping date", partner_ref: "Seller number (id_partner)", unit_cost: "Cost of one unit",
  barcode: "Barcode", period_month: "Month", units_opening: "Units at the start", units_lost: "Units lost or found", units_closing: "Units at the end",
  reason: "Reason", credit_amount: "Money in (credit)", debit_amount: "Money out (debit)",
};
export function fieldLabel(field: string): string {
  const words = field.replaceAll("_", " ");
  return FIELD[field] ?? `${words[0].toUpperCase()}${words.slice(1)}`;
}

const FINAL: readonly UploadState[] = ["processed", "failed", "cancelled", "expired", "reset"];
export const hasEnded = ({ state }: Upload) => FINAL.includes(state);
/** Something was saved from it, or read and not saved yet. */
export const canReset = ({ state }: Upload) =>
  ["processed", "identified", "mapped", "validated", "previewed"].includes(state);
/** Only what the file store has confirmed. */
export const rawFilesDeleted = ({ files }: Upload) => files.every((file) => file.raw_deleted_at !== null);

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 ** 2).toFixed(1).replace(/\.0$/, "")} MB`;
}

export const formatCount = (count: number) => count.toLocaleString("en-US");
export const rowsText = (count: number) => `${formatCount(count)} ${count === 1 ? "row" : "rows"}`;

const time = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dubai", hour: "2-digit", minute: "2-digit" });
const day = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Dubai" });
export function formatMoment(iso: string): string {
  const moment = new Date(iso);
  return `${formatDate(day.format(moment))}, ${time.format(moment)} UAE time`;
}

/** Marketplaces also give out tab-separated reports as .txt. The server finds the separator by itself. */
const TYPE_OF: Record<string, UploadFileType> = {
  csv: "csv", txt: "csv", tsv: "csv", tab: "csv", xlsx: "xlsx", xlsm: "xlsx", xls: "xlsx",
};
/** Never a table. Any other ending goes to the server, which looks at the content and says what is wrong with it. */
const NO_TABLE = new Set(["pdf", "doc", "docx", "ppt", "pptx", "png", "jpg", "jpeg", "gif", "heic", "zip", "rar", "7z"]);

/** Looks at the name and size only. The server looks at the content. */
export function checkFile(
  file: Pick<File, "name" | "size">, limits: UploadList["limits"],
): { type: UploadFileType } | { problem: string } {
  const ending = file.name.split(".").pop()!.toLowerCase();
  const type = TYPE_OF[ending] ?? "csv";
  if (NO_TABLE.has(ending) || !limits.file_types.includes(type)) return { problem: "Use a CSV, TSV, TXT or Excel (.xlsx) file." };
  if (file.size === 0) return { problem: "This file is empty." };
  if (file.size > limits.max_file_bytes)
    return { problem: `This file is larger than ${formatBytes(limits.max_file_bytes)}.` };
  return { type };
}

export const STEPS = {
  send: "Sending the files",
  inspect: "Opening the files safely",
  identify: "Recognising the report",
  map: "Matching the columns",
  validate: "Reading every row",
  preview: "Preparing the preview",
} as const;
export type Step = keyof typeof STEPS;

export interface Choice {
  accountId: string;
  /** Only if the files hold more than one report. */
  report?: ReportType;
  /** What the person said, for files that do not name one currency, or to correct what they name. */
  currency?: CurrencyCode;
  /** By the content of the file, so that they still hold when the same files go into a new upload. */
  sheets?: SheetWish[];
  /** 01/02/2026 is 2 January. */
  monthFirst?: boolean;
  /** Reads files again that were saved before, and replaces what was saved from them. */
  replace?: boolean;
  /** First and last day, for a report in which no row has a date. */
  period?: [string, string];
}
export interface SheetWish {
  sha256: string;
  sheetNumber: number;
  /** By column number. Without it the server finds the columns by itself. No other sheet of the file is read. */
  columns?: Record<string, string>;
}

export type Problems = Record<string, string>;
export type Outcome =
  /** The server needs another account, or an answer about the files. */
  | { at: "choose"; id: string; message: string | null; found?: Identification }
  /** `problems` has the reasons for the files that were left out. */
  | { at: "preview"; preview: Preview; problems: Problems }
  | { at: "saved"; result: ImportResult }
  /** `problems` is by file id, and empty if the reason is only known as `failure_code`. */
  | { at: "ended"; upload: Upload; problems: Problems };

const NEWER = "The app has changed since you opened this page. Reload the page to go on. Nothing was lost.";
const details = (problems: Preview["problems"]): Problems =>
  Object.fromEntries(Object.entries(problems).map(([file, { detail }]) => [file, detail]));
const reasons = (files: { file_id: string; problem: { detail: string } | null }[]): Problems =>
  Object.fromEntries(files.flatMap(({ file_id, problem }) => (problem ? [[file_id, problem.detail]] : [])));

/** A chosen sheet is the only one of its file, so the others are switched off. */
const sheetChoices = (wishes: SheetWish[], upload: Upload, sheetsOf: ReadonlyMap<string, number>): SheetChoice[] =>
  wishes.flatMap(({ sha256, sheetNumber, columns }) => {
    const file = upload.files.find((item) => item.sha256 === sha256);
    if (!file) return [];
    return Array.from({ length: Math.max(sheetsOf.get(file.id) ?? 0, sheetNumber) }, (_, index) => ({
      file_id: file.id, sheet_number: index + 1, is_used: index + 1 === sheetNumber,
      columns: index + 1 === sheetNumber ? columns ?? null : null,
    }));
  });

/**
 * Takes an upload from wherever it is to its preview. It asks the server where
 * that is, so it can be called again after a lost answer or on another day.
 */
export async function readUpload(
  client: UploadsApi, id: string, choice: Choice | null, onStep: (step: Step) => void, signal: AbortSignal,
  /** What the server saw in the files, before any answer that it may need. */
  onFound?: (found: Identification) => void,
): Promise<Outcome> {
  let upload = await client.getUpload(id);
  let problems: Problems = {};
  const sheetsOf = new Map<string, number>();
  for (;;) {
    signal.throwIfAborted();
    switch (upload.state) {
      case "uploaded": {
        onStep("inspect");
        const found = await client.inspectUpload(id);
        ({ upload } = found);
        problems = reasons(found.files);
        for (const file of found.files) sheetsOf.set(file.file_id, file.sheets.length);
        break;
      }
      case "inspected": {
        if (!choice) return { at: "choose", id, message: null };
        onStep("identify");
        try {
          const { sheets: wishes = [], accountId, report, currency, monthFirst, replace } = choice;
          if (wishes.length > 0 && sheetsOf.size === 0) // It was opened before, so the number of sheets is not known here.
            for (const file of (await client.inspectUpload(id)).files) sheetsOf.set(file.file_id, file.sheets.length);
          const found = await client.identifyUpload(id, { accountId, report, currency, monthFirst, replace, sheets: sheetChoices(wishes, upload, sheetsOf) });
          onFound?.(found);
          if (found.needs === "unknown") throw new Error(NEWER);
          if (found.needs) return { at: "choose", id, message: null, found };
          ({ upload } = found);
          problems = { ...problems, ...reasons(found.files) };
        } catch (cause) {
          if (cause instanceof ApiError && (cause.status === 409 || cause.status === 404))
            return { at: "choose", id, message: cause.message };
          throw cause;
        }
        break;
      }
      case "identified": {
        onStep("map");
        const found = await client.mapUpload(id);
        ({ upload } = found);
        problems = { ...problems, ...reasons(found.files) };
        break;
      }
      case "mapped": {
        onStep("validate");
        const found = await client.validateUpload(id);
        ({ upload } = found);
        problems = { ...problems, ...details(found.problems) };
        break;
      }
      case "validated":
      case "previewed": {
        onStep("preview");
        const preview = await client.previewUpload(id, upload.state === "validated" ? choice?.period : undefined);
        problems = { ...problems, ...details(preview.problems) };
        if (!hasEnded(preview.upload)) return { at: "preview", preview, problems };
        ({ upload } = preview);
        break;
      }
      case "confirmed":
      case "processing":
        throw new ApiError("This upload is being saved. Look again in a moment.", 409);
      case "unknown":
        throw new Error(NEWER);
      case "processed":
        return { at: "saved", result: await client.uploadResult(id) };
      default:
        return { at: "ended", upload, problems };
    }
  }
}
