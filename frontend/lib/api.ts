import {
  checkAddedMember, checkAnalytics, checkExpense, checkMembers, checkExpenseList, checkFlags, checkIdentification, checkInspection, checkMarketplaceAccount,
  checkMarketplaceAccounts, checkMe, checkOverview, checkPasswordSaved, checkUpload, checkUploadFile, checkUploadList, checkSavedHistory, checkValidation,
  checkCurrencies, checkHeldRows, checkImportResult, checkOrder, checkOrders, checkPreview,
} from "./contract";
import { checkCost, checkFees, checkPayout, checkPayouts, checkProducts, checkReconciliation } from "./contract-reports";
import type { Issue } from "./issues";
import { mockApi } from "./mock-api";
import type { Period } from "./period";
import type {
  AddedMember, AdvisorFlag, Analytics, Currencies, CurrencyCode, Expense, ExpenseInput, ExpenseList, Identification, Inspection, Marketplace, MarketplaceAccount, Me, OverviewResponse, PasswordSaved, Upload, UploadFile,
  ReportType, SavedHistory, UploadFileType, UploadList, Validation, ImportResult, Preview,
  Classification, ConfirmChoices, HeldRows, SheetChoice, TeamMember, OrderDetail, OrderMatch, OrderPage, OrderStage,
  FeesPage, Payout, PayoutPage, ProductCode, ProductCost, ProductPage, Reconciliation,
} from "./types";

export interface ReportQuery extends Period {
  marketplace: Marketplace;
  /** Without it, the server takes the one of the latest saved report, and says which in its answer. */
  currency?: CurrencyCode;
}

export type CodeRef = Pick<ProductCode, "account_id" | "sku">;

export interface OrdersQuery extends ReportQuery {
  stage?: OrderStage;
  match?: OrderMatch;
  /** Only orders that this statement pays for. */
  statementId?: string;
  /** Part of an order number or product code. */
  search?: string;
  offset?: number;
}

/**
 * Everything the pages need from the backend.
 *
 * Amounts are decimal strings in both directions. The backend's Money type
 * always sends two decimals, and `contract.ts` checks every answer.
 *
 * `key` is an idempotency key. Create one for each thing a person does, and
 * pass the same key and details on every retry, so nothing is saved twice.
 */
export interface FinanceApi {
  /** The currencies that anything is saved in. */
  getCurrencies(): Promise<Currencies>;
  /** Null while the server has no reports yet. */
  getOverview(query: ReportQuery): Promise<OverviewResponse | null>;
  /** What the saved statements add up to. Null on sample data, which has no statements. */
  getAnalytics(query: ReportQuery): Promise<Analytics | null>;
  /** Null while the server has no reports yet. */
  listAdvisorFlags(query: ReportQuery): Promise<AdvisorFlag[] | null>;
  /** Null on sample data, which has no orders. */
  listOrders(query: OrdersQuery): Promise<OrderPage | null>;
  getOrder(accountId: string, orderRef: string, currency: CurrencyCode): Promise<OrderDetail>;
  /** This and the two below are null on sample data, which has no statements. */
  getPayouts(query: ReportQuery): Promise<PayoutPage | null>;
  /** What the saved reports of the range say about each other. Null on sample data, too. */
  getReconciliation(query: ReportQuery): Promise<Reconciliation | null>;
  getFees(query: ReportQuery): Promise<FeesPage | null>;
  getProducts(query: ReportQuery): Promise<ProductPage | null>;
  /** What the member saw on the bank statement. Fails with 409 if the payout is confirmed or changed meanwhile. */
  confirmPayout(payout: Payout, bankAmount: string, receivedOn: string, currency: CurrencyCode): Promise<Payout>;
  takeBackPayout(payout: Payout, currency: CurrencyCode): Promise<void>;
  /** `replaces` is the cost from the same day that the member corrects. */
  saveCost(code: CodeRef, unitCost: string, effectiveFrom: string, replaces: string | null, currency: CurrencyCode): Promise<ProductCost>;
  takeBackCost(id: string): Promise<void>;
  /** Two codes that are one product share its costs. Null takes the code out again. */
  joinCodes(code: CodeRef, to: CodeRef | null): Promise<void>;
  /** Always every entry in that currency. `period` narrows the actual totals only. */
  listExpenses(period?: Period, currency?: CurrencyCode): Promise<ExpenseList>;
  createExpense(input: ExpenseInput, key: string): Promise<Expense>;
  /** Fails with 409 if the entry is no longer at `version`. */
  updateExpense(id: string, input: ExpenseInput, version: number): Promise<Expense>;
  /** Soft delete. Deleting a reversal makes the original entry count again. */
  deleteExpense(id: string): Promise<void>;
  /** Undoes a delete. The entry keeps its id, dates and sample label. */
  restoreExpense(id: string): Promise<Expense>;
  /** Adds an equal and opposite entry on `date`. The original stays for audit. */
  reverseExpense(id: string, date: string, key: string): Promise<Expense>;
  deleteSampleExpenses(): Promise<void>;
}

export interface SessionApi {
  /** Null when nobody is signed in. */
  me(): Promise<Me | null>;
  signIn(email: string, password: string): Promise<Me>;
  signOut(): Promise<void>;
  chooseOrganization(id: string): Promise<Me>;
  /** Resolves the same way whether or not there is an account. */
  requestPasswordLink(email: string): Promise<void>;
  /** Signs the person out everywhere, and then in again here. */
  setPassword(token: string, password: string): Promise<PasswordSaved>;
  /** For someone without an organization. The server gives them an empty one of their own. */
  openOrganization(): Promise<Me>;
  /** The one that the session works in. Only an owner may. */
  renameOrganization(name: string): Promise<void>;
  /** Calls `listener` when the server says that the session is over. Returns a function that stops it. */
  onSessionEnded(listener: () => void): () => void;
}

/** Statement files. There is no sample version, because sample data has no server to send a file to. */
export interface UploadsApi {
  /** Open uploads first, and the limits to check a file against before sending it. */
  listUploads(): Promise<UploadList>;
  getUpload(id: string): Promise<Upload>;
  startUpload(): Promise<Upload>;
  /** Sending the same file again is safe. `signal` stops a file halfway, and the server then keeps nothing of it. */
  addUploadFile(id: string, file: Blob, type: UploadFileType, signal?: AbortSignal): Promise<UploadFile>;
  /** Opens every file, which can take a minute. One bad file ends the upload, so look at `upload.state`. */
  inspectUpload(id: string): Promise<Inspection>;
  listMarketplaceAccounts(): Promise<MarketplaceAccount[]>;
  addMarketplaceAccount(marketplace: MarketplaceAccount["marketplace"], name: string): Promise<MarketplaceAccount>;
  /** Finds the report. If the server needs an answer first, `needs` says which. */
  identifyUpload(id: string, choice: {
    accountId: string; report?: ReportType; currency?: CurrencyCode; sheets?: SheetChoice[]; monthFirst?: boolean; replace?: boolean;
  }): Promise<Identification>;
  /** Accepts the columns that Identify showed. */
  mapUpload(id: string): Promise<Identification>;
  /** Reads every row. What is not understood is held for review, and the rest is converted. */
  validateUpload(id: string): Promise<Validation>;
  /** The first and last day are only for rows without any date. */
  previewUpload(id: string, period?: [string, string]): Promise<Preview>;
  /** Saves exactly what this preview showed. Use one key for each confirmation, and send it again on a retry. */
  confirmUpload(id: string, previewFingerprint: string, idempotencyKey: string, choices: ConfirmChoices): Promise<ImportResult>;
  uploadResult(id: string): Promise<ImportResult>;
  /** Corrects a saved upload. No amount changes, it only counts on the pages of the other currency from then on. */
  changeCurrency(id: string, currency: CurrencyCode, insteadOf: CurrencyCode): Promise<Upload>;
  /** As they are now, with what members decided since the upload was saved. */
  heldRows(id: string): Promise<HeldRows>;
  /** All of the rows or none. An amount is only for one row, in place of the one that was read. */
  decideHeldRows(id: string, rowIds: string[], classification: Classification, amount: string | null): Promise<HeldRows>;
  reopenHeldRows(id: string, rowIds: string[]): Promise<HeldRows>;
  /** Takes a saved upload out of every figure, or an open one back to its files. `wasSaved` is what the person saw. */
  resetUpload(id: string, wasSaved: boolean): Promise<Upload>;
  /** What `clearHistory` would delete. Null means the whole workspace. */
  savedHistory(accountId: string | null): Promise<SavedHistory>;
  /** Deletes it for good. For owners only, and refused if `uploads` is no longer the number that is there. */
  clearHistory(accountId: string | null, uploads: number): Promise<SavedHistory>;
  /** Ends the upload. Look at `raw_deleted_at` before saying that a file is gone. */
  cancelUpload(id: string): Promise<Upload>;
}

export const EXPORT_KINDS = ["statement-lines", "orders", "payouts", "products", "held-rows", "expenses"] as const;
export type ExportKind = (typeof EXPORT_KINDS)[number];

/** Files to download. There is no sample version, because the server writes them. */
export interface ExportsApi {
  /** A CSV file with the rows behind a page, for the same range. Expenses ignore the marketplace. */
  exportTable(kind: ExportKind, query: ReportQuery): Promise<Blob>;
  /** A ZIP file with every saved record. For owners only. */
  exportEverything(): Promise<Blob>;
}

/** The people of one workspace. Only an owner can change them. */
export interface TeamApi {
  members(): Promise<TeamMember[]>;
  addMember(email: string, role: TeamMember["role"]): Promise<AddedMember>;
  removeMember(userId: string): Promise<void>;
  /** Emails a new link to someone who has not used theirs. */
  inviteAgain(userId: string): Promise<void>;
}

/** Problems that people report from the bottom of a page. */
export interface IssuesApi {
  /** Resolves only when the email service took the report. */
  reportIssue(issue: Issue): Promise<void>;
}

/** `status` is 0 when no answer arrived, so the server may or may not have done the work. */
export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = "ApiError";
  }
}

/** For an answer without a reason, such as one from the network in front of the server while it restarts. */
const withoutDetail = (status: number) =>
  status >= 500
    ? `The server could not answer just now (error ${status}). Wait a minute and try again.`
    : `The server did not accept this (error ${status}). Reload the page and try again.`;

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  body?: unknown;
  /** Sent as it is, instead of a JSON body. */
  file?: Blob;
  signal?: AbortSignal;
  key?: string;
}

export function createHttpApi(baseUrl: string): FinanceApi & SessionApi & UploadsApi & ExportsApi & IssuesApi & TeamApi {
  // Kept in memory only. After a page load, `me` asks for it again.
  let csrfToken: string | null = null;
  const listeners = new Set<() => void>();

  async function send(
    path: string, { method = "GET", body, file, signal, key }: RequestOptions = {},
  ): Promise<Response> {
    const sentToken = csrfToken;
    const headers: Record<string, string> = {};
    if (file) headers["Content-Type"] = "application/octet-stream";
    else if (body !== undefined) headers["Content-Type"] = "application/json";
    if (method !== "GET" && sentToken) headers["X-CSRF-Token"] = sentToken;
    if (key) headers["Idempotency-Key"] = key;

    const response = await fetch(`${baseUrl.replace(/\/$/, "")}${path}`, {
      method, headers, credentials: "include", signal,
      body: file ?? (body === undefined ? undefined : JSON.stringify(body)),
    }).catch(() => {
      signal?.throwIfAborted();
      throw new ApiError("The server did not answer. Check your connection and try again.", 0);
    });
    if (!response.ok) {
      const problem = await response.json().catch(() => null);
      const detail = typeof problem?.detail === "string" ? problem.detail : withoutDetail(response.status);
      // A late answer to an old session must not end a newer one.
      if (response.status === 401 && sentToken && sentToken === csrfToken) {
        csrfToken = null;
        for (const listener of listeners) listener();
      }
      throw new ApiError(detail, response.status);
    }
    return response;
  }
  async function request<T>(path: string, check: (value: unknown) => T, options?: RequestOptions): Promise<T> {
    const response = await send(path, options);
    return check(response.status === 204 ? undefined : await response.json());
  }
  async function download(path: string, type: string): Promise<Blob> {
    const file = await (await send(path)).blob().catch(() => {
      throw new ApiError("The download stopped halfway. Please try again.", 0);
    });
    if (!file.type.startsWith(type)) throw new ApiError("The server did not send a file. Please try again.", 0);
    return file;
  }
  const nothing = () => undefined;
  const range = ({ from, to, marketplace, currency }: ReportQuery) =>
    new URLSearchParams({ from, to, marketplace, ...(currency && { currency }) });
  const expense = (id: string) => `/v1/expenses/${encodeURIComponent(id)}`;
  const upload = (id: string) => `/v1/uploads/${encodeURIComponent(id)}`;
  const orNullOn = (status: number) => (cause: unknown) => {
    if (cause instanceof ApiError && cause.status === status) return null;
    throw cause;
  };
  const remember = (me: Me) => {
    csrfToken = me.csrf_token;
    return me;
  };

  return {
    getCurrencies: () => request("/v1/currencies", checkCurrencies),
    // A server from before this page answers 404.
    getOverview: (query) =>
      request(`/v1/overview?${range(query)}`, checkOverview).catch(orNullOn(404)),
    getAnalytics: (query) =>
      request(`/v1/analytics?${range(query)}`, checkAnalytics),
    listOrders: ({ stage, match, statementId, search, offset, ...pages }) => {
      const query = range(pages);
      if (stage) query.set("stage", stage);
      if (match) query.set("match", match);
      if (statementId) query.set("statement_id", statementId);
      if (search) query.set("q", search);
      if (offset) query.set("offset", String(offset));
      // A server from before this page has no such route. The rest of the page does not depend on it.
      return request(`/v1/analytics/orders?${query}`, checkOrders).catch(orNullOn(404));
    },
    getOrder: (accountId, orderRef, currency) =>
      request(`/v1/analytics/orders/${encodeURIComponent(accountId)}/${encodeURIComponent(orderRef)}?currency=${currency}`, checkOrder),
    getPayouts: (query) => request(`/v1/payouts?${range(query)}`, checkPayouts).catch(orNullOn(404)),
    getReconciliation: (query) => request(`/v1/reconciliation?${range(query)}`, checkReconciliation).catch(orNullOn(404)),
    getFees: (query) => request(`/v1/fees?${range(query)}`, checkFees).catch(orNullOn(404)),
    getProducts: (query) => request(`/v1/products?${range(query)}`, checkProducts).catch(orNullOn(404)),
    confirmPayout: ({ account_id, payout_ref, expected }, bank_amount, received_on, currency) =>
      request("/v1/payouts/confirm", checkPayout, {
        method: "POST", body: { account_id, payout_ref, expected, bank_amount, received_on, currency },
      }),
    takeBackPayout: ({ account_id, payout_ref }, currency) =>
      request("/v1/payouts/take-back", nothing, { method: "POST", body: { account_id, payout_ref, currency } }),
    saveCost: ({ account_id, sku }, unit_cost, effective_from, replaces, currency) =>
      request("/v1/products/costs", checkCost, {
        method: "POST", body: { account_id, sku, unit_cost, effective_from, replaces, currency },
      }),
    takeBackCost: (id) =>
      request(`/v1/products/costs/${encodeURIComponent(id)}/take-back`, nothing, { method: "POST" }),
    joinCodes: ({ account_id, sku }, to) =>
      request("/v1/products/join", nothing, {
        method: "POST", body: { account_id, sku, to: to && { account_id: to.account_id, sku: to.sku } },
      }),
    listAdvisorFlags: (query) =>
      request(`/v1/advisor/flags?${range(query)}`, checkFlags).catch(orNullOn(404)),
    listExpenses: (period, currency) => {
      const query = new URLSearchParams({ ...(period && { from: period.from, to: period.to }), ...(currency && { currency }) });
      return request(query.size > 0 ? `/v1/expenses?${query}` : "/v1/expenses", checkExpenseList);
    },
    createExpense: (input, key) => request("/v1/expenses", checkExpense, { method: "POST", body: input, key }),
    updateExpense: (id, input, version) =>
      request(expense(id), checkExpense, { method: "PUT", body: { ...input, version } }),
    deleteExpense: (id) => request(expense(id), nothing, { method: "DELETE" }),
    restoreExpense: (id) => request(`${expense(id)}/restore`, checkExpense, { method: "POST" }),
    reverseExpense: (id, date, key) =>
      request(`${expense(id)}/reverse`, checkExpense, { method: "POST", body: { date }, key }),
    // The server holds no sample entries, so there is nothing to ask it for.
    deleteSampleExpenses: async () => {},

    listUploads: () => request("/v1/uploads", checkUploadList),
    getUpload: (id) => request(upload(id), checkUpload),
    startUpload: () => request("/v1/uploads", checkUpload, { method: "POST" }),
    addUploadFile: (id, file, type, signal) =>
      request(`${upload(id)}/files?file_type=${type}`, checkUploadFile, { method: "POST", file, signal }),
    inspectUpload: (id) => request(`${upload(id)}/inspect`, checkInspection, { method: "POST" }),
    listMarketplaceAccounts: () => request("/v1/marketplace-accounts", checkMarketplaceAccounts),
    addMarketplaceAccount: (marketplace, name) =>
      request("/v1/marketplace-accounts", checkMarketplaceAccount, {
        method: "POST", body: { marketplace, display_name: name },
      }),
    identifyUpload: (id, { accountId, report, currency, sheets, monthFirst, replace }) =>
      request(`${upload(id)}/identify`, checkIdentification, {
        method: "POST", body: {
          marketplace_account_id: accountId, report_type: report ?? null, currency: currency ?? null,
          sheets: sheets ?? [], month_first: monthFirst ?? false, replace: replace ?? false,
        },
      }),
    mapUpload: (id) => request(`${upload(id)}/map`, checkIdentification, { method: "POST" }),
    validateUpload: (id) => request(`${upload(id)}/validate`, checkValidation, { method: "POST" }),
    previewUpload: (id, period) => request(`${upload(id)}/preview`, checkPreview, {
      method: "POST", ...(period && { body: { period } }),
    }),
    confirmUpload: (id, previewFingerprint, key, choices) => request(`${upload(id)}/confirm`, checkImportResult, {
      method: "POST", key, body: {
        preview_fingerprint: previewFingerprint, use_report: choices.useReport ?? [], rows: choices.rows ?? [],
        labels: choices.labels ?? [], rebuild_anyway: choices.rebuildAnyway ?? false,
        other_seller: choices.otherSeller ?? false, currency: choices.currency ?? null,
      },
    }),
    changeCurrency: (id, currency, insteadOf) =>
      request(`${upload(id)}/currency`, checkUpload, { method: "PUT", body: { currency, instead_of: insteadOf } }),
    uploadResult: (id) => request(`${upload(id)}/result`, checkImportResult),
    heldRows: (id) => request(`${upload(id)}/held-rows`, checkHeldRows),
    decideHeldRows: (id, rowIds, classification, amount) => request(`${upload(id)}/held-rows/decide`, checkHeldRows, {
      method: "POST", body: { row_ids: rowIds, classification, amount },
    }),
    reopenHeldRows: (id, rowIds) =>
      request(`${upload(id)}/held-rows/reopen`, checkHeldRows, { method: "POST", body: { row_ids: rowIds } }),
    resetUpload: (id, wasSaved) =>
      request(`${upload(id)}/reset`, checkUpload, { method: "POST", body: { was_saved: wasSaved } }),
    savedHistory: (accountId) => request(
      `/v1/saved-history${accountId ? `?marketplace_account_id=${encodeURIComponent(accountId)}` : ""}`, checkSavedHistory,
    ),
    clearHistory: (accountId, uploads) => request("/v1/saved-history/clear", checkSavedHistory, {
      method: "POST", body: { marketplace_account_id: accountId, uploads, confirm: "CLEAR" },
    }),
    cancelUpload: (id) => request(`${upload(id)}/cancel`, checkUpload, { method: "POST" }),

    exportTable: (kind, query) => download(`/v1/exports/${kind}?${range(query)}`, "text/csv"),
    exportEverything: () => download("/v1/exports/everything", "application/zip"),
    reportIssue: (issue) => send("/v1/issues", { method: "POST", body: issue }).then(() => undefined),

    members: () => request("/v1/members", checkMembers),
    addMember: (email, role) => request("/v1/members", checkAddedMember, { method: "POST", body: { email, role } }),
    inviteAgain: (userId) =>
      send(`/v1/members/${encodeURIComponent(userId)}/invitation`, { method: "POST" }).then(() => undefined),
    removeMember: (userId) => send(`/v1/members/${encodeURIComponent(userId)}`, { method: "DELETE" }).then(() => undefined),

    requestPasswordLink: (email) =>
      send("/v1/auth/password-link", { method: "POST", body: { email } }).then(() => undefined),
    setPassword: (token, password) =>
      request("/v1/auth/password", checkPasswordSaved, { method: "POST", body: { token, password } }).then((saved) => {
        if (saved.me) remember(saved.me);
        return saved;
      }),
    openOrganization: () => request("/v1/auth/organization", checkMe, { method: "POST" }).then(remember),
    renameOrganization: (name) => send("/v1/organization", { method: "PUT", body: { name } }).then(() => undefined),
    me: () => request("/v1/auth/me", checkMe).then(remember).catch(orNullOn(401)),
    signIn: (email, password) =>
      request("/v1/auth/login", checkMe, { method: "POST", body: { email, password } }).then(remember),
    async signOut() {
      // 401 means that the session was already over.
      await request("/v1/auth/logout", nothing, { method: "POST" }).catch(orNullOn(401));
      csrfToken = null;
    },
    chooseOrganization: (id) =>
      request("/v1/auth/organization", checkMe, { method: "PUT", body: { organization_id: id } }).then(remember),
    onSessionEnded(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL;

// Fail closed: a deploy that forgot the URL must not quietly serve sample figures.
if (!baseUrl && process.env.NODE_ENV === "production" && process.env.NEXT_PUBLIC_USE_SAMPLE_DATA !== "true")
  throw new Error("Set NEXT_PUBLIC_API_BASE_URL, or NEXT_PUBLIC_USE_SAMPLE_DATA=true for a demo build.");

// Anything else, such as an address copied with brackets around it, would be called as a page of this app.
if (baseUrl && !(URL.canParse(baseUrl) && new URL(baseUrl).origin === baseUrl))
  throw new Error("NEXT_PUBLIC_API_BASE_URL must be the address alone, such as https://api.example.com, with no slash at the end.");

/** True while the app runs on sample data held in this browser. */
export const isMockApi = !baseUrl;

const httpApi = baseUrl ? createHttpApi(baseUrl) : null;

/** Set NEXT_PUBLIC_API_BASE_URL to switch from sample data to FastAPI. */
export const api: FinanceApi = httpApi ?? mockApi;

/** Null on sample data, which has no sign-in. */
export const sessionApi: SessionApi | null = httpApi;

/** Null on sample data. */
export const uploadsApi: UploadsApi | null = httpApi;

/** Null on sample data. */
export const exportsApi: ExportsApi | null = httpApi;
export const issuesApi: IssuesApi | null = httpApi;
export const teamApi: TeamApi | null = httpApi;
