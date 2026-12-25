import { ApiError, type UploadsApi } from "./api";
import { formatDate } from "./period";
import type { FILE_PROBLEMS, IGNORED_REASONS, REPORT_PROBLEMS } from "./codes";
import type {
  ImportResult, LineTotal, MarketplaceAccount, Preview, ReportType, SideKind, SideState, Upload, UploadFileType,
  UploadList, UploadState,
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
  unknown: { title: "Report that this page does not know yet", marketplace: null },
};

export const LINE_LABEL: Record<LineTotal["line_type"], string> = {
  sale: "Sales", refund: "Refunds", fee: "Marketplace fees", vat: "VAT", reserve_held: "Reserve held back",
  reserve_released: "Reserve released", adjustment: "Adjustments",
  unknown: "Other lines",
};

export const SIDE_LABEL: Record<SideKind, string> = {
  return: "Returned items", refund: "Refunds", adjustment: "Adjustments", reimbursement: "Reimbursements",
  reserve: "Reserves", payout: "Payouts", fee_invoice: "Tax invoices for fees", unknown: "Other records",
};
export const SIDE_STATE_LABEL: Record<SideState, string> = {
  pending: "Waiting", done: "Done", rejected: "Rejected", unknown: "Status not clear",
};

/** Why a row was left out on purpose. A newer server may have a reason, so an unknown one is shown as it is. */
const IGNORED: Record<(typeof IGNORED_REASONS)[number], string> = {
  statement_header: "statement headings", cancelled: "cancelled orders", not_shipped: "orders not shipped yet",
  already_imported: "already saved before", total_row: "total rows of the sheet", repeated_header: "repeated column names",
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
  too_many_statements: "a file has too many statements",
};
export const failureLabel = (code: string | null) =>
  (code && FAILURE[code as keyof typeof FAILURE]) || "a file could not be used";

/** The same for one file that was set aside. "This report was already saved" and so on. */
export const refusalText = (code: string | null) => {
  const text = failureLabel(code);
  return `${text[0].toUpperCase()}${text.slice(1)}.`;
};

const FINAL: readonly UploadState[] = ["processed", "failed", "cancelled", "expired"];
export const hasEnded = ({ state }: Upload) => FINAL.includes(state);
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
  /** What the person said, for a report that states no currency. */
  currency?: "AED";
}

export type Problems = Record<string, string>;
export type Outcome =
  /** The server needs another account, or to know which report. */
  | { at: "choose"; id: string; message: string | null; needsCurrency?: boolean }
  | { at: "preview"; preview: Preview }
  | { at: "saved"; result: ImportResult }
  /** `problems` is by file id, and empty if the reason is only known as `failure_code`. */
  | { at: "ended"; upload: Upload; problems: Problems };

const reasons = (files: { file_id: string; problem: { detail: string } | null }[]): Problems =>
  Object.fromEntries(files.flatMap(({ file_id, problem }) => (problem ? [[file_id, problem.detail]] : [])));

/**
 * Takes an upload from wherever it is to its preview. It asks the server where
 * that is, so it can be called again after a lost answer or on another day.
 */
export async function readUpload(
  client: UploadsApi, id: string, choice: Choice | null, onStep: (step: Step) => void, signal: AbortSignal,
): Promise<Outcome> {
  let upload = await client.getUpload(id);
  let problems: Problems = {};
  for (;;) {
    signal.throwIfAborted();
    switch (upload.state) {
      case "uploaded": {
        onStep("inspect");
        const found = await client.inspectUpload(id);
        ({ upload } = found);
        problems = reasons(found.files);
        break;
      }
      case "inspected": {
        if (!choice) return { at: "choose", id, message: null };
        onStep("identify");
        try {
          const found = await client.identifyUpload(id, choice);
          if (found.needs_currency) return { at: "choose", id, message: null, needsCurrency: true };
          ({ upload } = found);
          problems = reasons(found.files);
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
        problems = reasons(found.files);
        break;
      }
      case "mapped": {
        onStep("validate");
        const found = await client.validateUpload(id);
        ({ upload } = found);
        problems = Object.fromEntries(Object.entries(found.problems).map(([file, { detail }]) => [file, detail]));
        break;
      }
      case "validated":
      case "previewed": {
        onStep("preview");
        const preview = await client.previewUpload(id);
        if (!hasEnded(preview.upload)) return { at: "preview", preview };
        ({ upload } = preview);
        problems = Object.fromEntries(Object.entries(preview.problems).map(([file, { detail }]) => [file, detail]));
        break;
      }
      case "confirmed":
      case "processing":
        throw new ApiError("This upload is being saved. Look again in a moment.", 409);
      case "unknown":
        throw new Error("The app has changed since you opened this page. Reload the page to go on. Nothing was lost.");
      case "processed":
        return { at: "saved", result: await client.uploadResult(id) };
      default:
        return { at: "ended", upload, problems };
    }
  }
}
