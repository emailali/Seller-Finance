// @vitest-environment jsdom
import assert from "node:assert/strict";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MotionGlobalConfig } from "framer-motion";
import { afterEach, beforeEach, test, vi } from "vitest";
import type { UploadsApi } from "@/lib/api";
import type { CurrencyFound, DecisionReview, HeldRow, HeldRows, HeldRowState, Identification, Inspection, MarketplaceAccount, Preview, Reading, ReportSheet, Upload, UploadState } from "@/lib/types";
import { checkPreview } from "@/lib/contract";

const mocks = vi.hoisted(() => ({ api: null as unknown, role: "owner" }));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  get uploadsApi() {
    return mocks.api;
  },
}));
vi.mock("@/components/session/session-provider", () => ({ useSession: () => ({ organization: { role: mocks.role } }) }));

import { ApiError } from "@/lib/api";
import { checkFile, formatBytes } from "@/lib/uploads";
import { FiltersProvider, useFilters } from "@/components/layout/filters-provider";
import { Uploads } from "./uploads";

const SHOP: MarketplaceAccount = { id: "shop", marketplace: "amazon_ae", display_name: "Main shop" };
const LIMITS = { max_file_bytes: 20 * 1024 ** 2, max_files: 10, file_types: ["csv", "xlsx"] as ("csv" | "xlsx")[] };

const previewRow = (number: number, more: Partial<HeldRow> = {}): HeldRow => ({
  file_id: "file-1", sheet_number: 1, sheet: null, row_number: number, reason: "unknown_line_type",
  detail: "The app does not know this label.", label: "Eid Surprise", order_ref: "404-1", posted_on: null, amount: null,
  action: "adjust", ...more,
});

const reading: Reading = {
  marketplace_account_id: "shop", report_type: "amazon_ae_settlement_v2",
  rows: { read: 1204, converted: 1200, ignored: { statement_header: 1 }, held_for_review: 3 },
  converted: {
    totals: [{ line_type: "sale", lines: 1200, amount: "90071992547409.93" }],
    statements: [{
      statement_ref: "S-1", period_start: "2026-01-01", period_end: "2026-01-14", period_is_from_rows: false, rows_without_date: 2, unclear: [],
      totals: [], held_amount: "3.25", read_total: "103.25", stated_total: null, difference: null, balance: "not_possible",
    }],
    payouts: [], orders: null, side_records: [], costs: null, unmapped_labels: [],
  },
  file_notes: [],
  held_for_review: {
    rows: 3, amount: "3.25",
    reasons: [{ reason: "unknown_line_type", detail: "The app does not know this label.", rows: 3, amount: "3.25" }],
    items: [previewRow(7)],
  },
  to_check_on_a_live_export: [{ code: "date_format", detail: "How real exports write dates." }],
};

const heldRow = (number: number, more: Partial<HeldRowState> = {}): HeldRowState => ({
  id: `row-${number}`, file_id: "file-1", sheet_number: 1, row_number: number, statement_ref: "S-1",
  reason: "unknown_line_type", detail: "The app does not know this label.", label: "Eid Surprise", order_ref: "404-1",
  posted_on: null, amount: "3.25", action: "classify", choices: ["commission", "sale"], decision: null, ...more,
});

/** One upload that moves through the steps, as the server does. */
class Server {
  state: UploadState = "uploaded";
  files: string[] = [];
  deleted = false;
  currency = "AED";
  note: string | null = null;
  calls: string[] = [];
  /** Replaces the answer of a call, once. */
  next: Partial<Record<keyof UploadsApi, () => Promise<unknown>>> = {};
  accounts = [SHOP];
  history = { uploads: 3, saved_reports: 1, decisions: 2, confirmed_payouts: 1 };
  held: HeldRows = {
    can_change: true, waiting: 4, decided: 0, rows: [heldRow(7), heldRow(8), heldRow(9, { amount: null, action: "adjust", label: "Principal" }),
      heldRow(10, { action: "upload_again", choices: [], label: "Nowhere" })],
  };

  upload = (): Upload => ({
    id: "u1", state: this.state, failure_code: null, report_type: null, marketplace_account_id: null, created_at: "2026-12-24T12:00:00Z",
    currency: this.currency, currency_found: "AED", currency_note: this.note, currency_note_is_unread: this.note !== null,
    files: this.files.map((sha256, index) => ({
      id: `file-${index + 1}`, file_type: "csv", size_bytes: 5, sha256, created_at: "2026-12-24T12:00:00Z",
      raw_expires_at: "2026-12-25T12:00:00Z", raw_deleted_at: this.deleted ? "2026-12-24T12:01:00Z" : null, refused_code: null,
    })),
  });

  preview = (): Preview => ({
    ...reading, currency: this.currency, upload: this.upload(), problems: {}, preview_fingerprint: "print", needs_period: false, can_repeat: false,
    replaces: { statements: [{ statement_ref: "S-1", lines: 9, total: "50.00", currency: "AED" }], order_lines: 0, side_records: 0 }, rebuild: null, decisions: [],
    dropped_columns: [{ file_id: "file-1", sheet: null, headers: ["ship-city"] }],
    missing_columns: [{ file_id: "file-1", sheet: null, headers: ["sku"] }],
    unused_sheets: [{ file_id: "file-1", sheet_number: 2, sheet: "Orders", rows: 30, report_type: "amazon_ae_all_orders" }],
    seller: { found: [], known: [], is_other: false },
  });

  private async answer<T>(name: keyof UploadsApi, args: unknown[], value: () => T): Promise<T> {
    this.calls.push([name, ...args].join(" "));
    const other = this.next[name];
    delete this.next[name];
    return other ? ((await other()) as T) : value();
  }
  private to<T>(state: UploadState, value: () => T) {
    return () => {
      this.state = state;
      return value();
    };
  }

  api: UploadsApi = {
    listUploads: () => this.answer("listUploads", [], () => ({
      uploads: this.files.length ? [this.upload()] : [], limits: LIMITS,
    })),
    listMarketplaceAccounts: () => this.answer("listMarketplaceAccounts", [], () => this.accounts),
    addMarketplaceAccount: (marketplace, name) => this.answer("addMarketplaceAccount", [marketplace, name], () => {
      this.accounts = [...this.accounts, { id: "new", marketplace, display_name: name }];
      return this.accounts.at(-1)!;
    }),
    getUpload: (id) => this.answer("getUpload", [id], this.upload),
    startUpload: () => this.answer("startUpload", [], this.to("uploaded", this.upload)),
    addUploadFile: (id, file, type) => this.answer("addUploadFile", [id, (file as File).name, type], () => {
      this.files.push(`sha-${(file as File).name}`);
      return this.upload().files.at(-1)!;
    }),
    inspectUpload: (id) => this.answer("inspectUpload", [id], this.to("inspected", (): Inspection => ({
      upload: this.upload(), files: [],
    }))),
    identifyUpload: (id, { accountId, report, currency, sheets, monthFirst, replace }) =>
      this.answer("identifyUpload", [
        id, accountId, report, ...(currency ? [currency] : []), ...(sheets?.length ? [JSON.stringify(sheets)] : []),
        ...(monthFirst ? ["month-first"] : []), ...(replace ? ["replace"] : []),
      ], () => {
        if (currency) this.currency = currency;
        return this.to("identified", this.identification)();
      }),
    mapUpload: (id) => this.answer("mapUpload", [id], this.to("mapped", this.identification)),
    validateUpload: (id) => this.answer("validateUpload", [id], this.to("validated", () => ({
      ...reading, upload: this.upload(), problems: {},
    }))),
    previewUpload: (id, period) => this.answer("previewUpload", [id, ...(period ?? [])], this.to("previewed", this.preview)),
    confirmUpload: (id, print, key, choices) => this.answer("confirmUpload", [
      id, print, key, ...(Object.keys(choices).length ? [JSON.stringify(choices)] : []),
    ], this.to("processed", this.result)),
    changeCurrency: (id, currency, insteadOf) => this.answer("changeCurrency", [id, currency, insteadOf], () => {
      this.currency = currency;
      return this.upload();
    }),
    uploadResult: (id) => this.answer("uploadResult", [id], this.result),
    heldRows: (id) => this.answer("heldRows", [id], () => this.held),
    decideHeldRows: (id, ids, what, amount) => this.answer("decideHeldRows", [id, ids.join("+"), what, amount], () => {
      const rows = this.held.rows.map((row) => !ids.includes(row.id) ? row : {
        ...row, decision: {
          kind: amount === null ? "classification" as const : "adjustment" as const, classification: what,
          amount: amount ?? row.amount!, decided_at: "2026-12-25T08:00:00Z", is_carried: false,
        },
      });
      return (this.held = { ...this.held, rows, waiting: rows.filter((row) => !row.decision).length });
    }),
    reopenHeldRows: (id, ids) => this.answer("reopenHeldRows", [id, ids.join("+")], () => {
      const rows = this.held.rows.map((row) => (ids.includes(row.id) ? { ...row, decision: null } : row));
      return (this.held = { ...this.held, rows, waiting: rows.filter((row) => !row.decision).length });
    }),
    resetUpload: (id, wasSaved) => this.answer("resetUpload", [id, wasSaved],
      this.to(wasSaved ? "reset" : "inspected", this.upload)),
    savedHistory: (accountId) => this.answer("savedHistory", [accountId], () => ({ marketplace_account_id: accountId, ...this.history })),
    clearHistory: (accountId, uploads) => this.answer("clearHistory", [accountId, uploads], () => {
      this.files = [];
      return { marketplace_account_id: accountId, ...this.history };
    }),
    cancelUpload: (id) => this.answer("cancelUpload", [id], this.to("cancelled", this.upload)),
  };
  identification = (): Identification => ({
    upload: this.upload(), marketplace_account_id: "shop", report_type: "amazon_ae_settlement_v2", needs: null, files: [],
    currency: this.currency, currency_found: null,
  });
  result = () => ({
    ...reading, upload: this.upload(), confirmed_at: "2026-12-24T21:30:00Z", replaced: { statements: [], order_lines: 0, side_records: 0 }, rebuild: null, decisions: [],
  });

  count = (name: keyof UploadsApi) => this.calls.filter((call) => call.startsWith(`${name} `) || call === name).length;
}

let server: Server;
beforeEach(() => {
  MotionGlobalConfig.skipAnimations = true;
  // jsdom lacks these, and the select and the radio buttons need them.
  Element.prototype.hasPointerCapture = () => false;
  Element.prototype.scrollIntoView = () => {};
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  server = new Server();
  mocks.api = server.api;
  mocks.role = "owner";
});
afterEach(cleanup);

/** What every page of the dashboard shows. */
const Shown = () => <span data-testid="shown">{useFilters().currency}</span>;

const csv = (name = "January.csv") => new File(["a,b\n1"], name, { type: "text/csv" });
const press = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));
async function open() {
  render(<FiltersProvider><Shown /><Uploads /></FiltersProvider>);
  await screen.findByRole("heading", { name: "Earlier uploads" });
}
async function choose(...files: File[]) {
  await userEvent.upload(screen.getByLabelText(/Choose files/), files, { applyAccept: false });
}
async function toPreview() {
  await open();
  await choose(csv());
  await press("Read the files");
  await screen.findByRole("heading", { name: /^Preview:/ });
}

test("the preview shows both sides, and what will not be saved", async () => {
  await toPreview();
  const converted = screen.getByRole("region", { name: "Converted" });
  within(converted).getByText("1,200 rows");
  within(converted).getByText("90,071,992,547,409.93");
  within(converted).getByText("None of these amounts is a profit.");
  within(converted).getByText("Left out on purpose: statement headings (1).");
  const held = screen.getByRole("region", { name: "Held for review" });
  within(held).getByText("3 rows", { selector: ".text-2xl" });
  within(held).getByText("Needs review");
  within(held).getByText("The app does not know this label.");

  const balance = screen.getAllByRole("region", { name: "FeeDiff: the file against the payout" })[0];
  within(balance).getByText("Cannot be checked");
  assert.match(balance.textContent!, /2 rows have no date, so only the statement period is known/);
  within(balance).getByText(/that is not a pass/);
  assert.equal(screen.queryByText("Matches stated total"), null);

  screen.getByText("Saving this replaces earlier imports");
  screen.getByText("ship-city", { exact: false });
  screen.getByText("sku", { exact: false, selector: "li" });
  screen.getByText(/all orders report\. It is saved as a report of its own/);
  screen.getByText("How real exports write dates.");
  screen.getByText("The first 1 of 3.");
  screen.getAllByText("Unreadable");
  assert.equal(server.count("confirmUpload"), 0, "nothing is saved by looking");
  assert.equal(document.activeElement?.textContent, "Preview: Amazon.ae settlement report (V2)");
});

test("the file name is shown but only its content is sent", async () => {
  await toPreview();
  assert.ok(screen.getAllByText(/January\.csv/).length >= 2);
  cleanup();
  await open();
  await press(/^Continue/);
  await screen.findByRole("heading", { name: /^Preview:/ });
  assert.equal(screen.queryByText(/January\.csv/), null);
  assert.ok(screen.getAllByText(/File 1/).length >= 2);
});

test("a retry after a lost answer confirms with the same key", async () => {
  await toPreview();
  server.next.confirmUpload = async () => {
    throw new ApiError("The server did not answer.", 0);
  };
  await press("Confirm AED and save");
  await screen.findByText(/nothing is saved twice/);
  server.deleted = true;
  await press("Confirm AED and save");
  await screen.findByRole("heading", { name: /^Saved:/ });
  screen.getByText(/The raw files were deleted\./);
  screen.getByText(/25 Dec 2026, 01:30 UAE time/);
  const [first, second] = server.calls.filter((call) => call.startsWith("confirmUpload"));
  assert.match(first, /^confirmUpload u1 print [0-9a-f-]{36}\.[0-9a-f]{64} \{"currency":"AED"\}$/);
  assert.equal(second, first);
});

test("a double click confirms once", async () => {
  await toPreview();
  let finish = () => {};
  server.next.confirmUpload = () => new Promise((resolve) => {
    finish = () => resolve(server.result());
  });
  await userEvent.dblClick(screen.getByRole("button", { name: "Confirm AED and save" }));
  assert.equal(server.count("confirmUpload"), 1);
  await act(async () => finish());
  await screen.findByRole("heading", { name: /^Saved:/ });
  screen.getByText(/not deleted yet/);
});

test("a file that the server refuses does not stop the others", async () => {
  await open();
  await choose(csv("good.csv"), csv("bad.csv"));
  const add = server.api.addUploadFile;
  server.api.addUploadFile = (id, file, type, signal) =>
    (file as File).name === "bad.csv" ? Promise.reject(new ApiError("This is not a CSV file.", 422)) : add(id, file, type, signal);
  await press("Read the files");
  await screen.findByRole("heading", { name: /^Preview:/ });
  const notes = screen.getByRole("region", { name: "About these files" });
  assert.match(notes.textContent!, /bad\.csv was not accepted, and nothing of it is used\. This is not a CSV file\./);
  assert.deepEqual([server.files, server.count("startUpload")], [["sha-good.csv"], 1]);
});

test("if no file is accepted, each one says why, and can be removed", async () => {
  await open();
  await choose(csv("bad.csv"));
  server.next.addUploadFile = () => Promise.reject(new ApiError("This is not a CSV file.", 422));
  await press("Read the files");
  await screen.findByText("Not accepted: This is not a CSV file.");
  screen.getByText("None of these files can be used. The reasons are below.");
  assert.equal(server.count("inspectUpload"), 0);
  await press("Remove bad.csv");
  await waitFor(() => assert.equal(server.count("cancelUpload"), 1));
});

test("sending goes on where the connection was lost", async () => {
  await open();
  await choose(csv("one.csv"), csv("two.csv"));
  const add = server.api.addUploadFile;
  let lost = false;
  server.api.addUploadFile = (id, file, type, signal) => {
    if ((file as File).name === "two.csv" && !lost) {
      lost = true;
      return Promise.reject(new ApiError("The server did not answer.", 0));
    }
    return add(id, file, type, signal);
  };
  await press("Read the files");
  await screen.findByText("The server did not answer.");
  await press("Read the files");
  await screen.findByRole("heading", { name: /^Preview:/ });
  assert.equal(server.count("startUpload"), 1);
  assert.deepEqual(server.files, ["sha-one.csv", "sha-two.csv"]);
});

test("files with two reports ask which one to save", async () => {
  await open();
  await choose(csv());
  server.next.identifyUpload = async () => {
    throw new ApiError("These files hold two reports. Choose one.", 409);
  };
  await press("Read the files");
  await screen.findByText("These files hold two reports. Choose one.");
  await userEvent.click(screen.getByRole("combobox", { name: "Report to save" }));
  const offered = screen.getAllByRole("option").map((option) => option.textContent!);
  assert.ok(offered.length > 2 && !offered.some((name) => name.includes("Noon")), "only reports of this marketplace");
  await userEvent.click(screen.getByRole("option", { name: "Amazon.ae all orders report" }));
  await press("Continue");
  await screen.findByRole("heading", { name: /^Preview:/ });
  assert.ok(server.calls.includes("identifyUpload u1 shop amazon_ae_all_orders"));
  assert.equal(server.count("inspectUpload"), 1, "it goes on from where it was");
});

test("a refused upload says which file and why, and nothing about a deletion that is not confirmed", async () => {
  await open();
  await choose(csv("good.csv"), csv("macros.csv"));
  server.next.inspectUpload = async () => {
    server.state = "failed";
    return {
      upload: server.upload(),
      files: [
        { file_id: "file-1", problem: null, sheets: [], reports: [] },
        { file_id: "file-2", problem: { code: "has_macros", detail: "This file has macros." }, sheets: [], reports: [] },
      ],
    };
  };
  await press("Read the files");
  await screen.findByRole("heading", { name: "This upload was refused" });
  assert.equal(screen.getByRole("alert").textContent, "macros.csv: This file has macros.");
  screen.getByText(/Nothing was saved\. The raw files are not deleted yet.*upload the other file again/);
});

test("a cancelled upload stays cancelled when a late answer arrives", async () => {
  await open();
  await choose(csv());
  let finish = () => {};
  server.next.validateUpload = () => new Promise((resolve) => {
    finish = () => resolve({ ...reading, upload: { ...server.upload(), state: "validated" }, problems: {} });
  });
  await press("Read the files");
  await screen.findAllByText("Reading every row");
  await press("Cancel this upload");
  await screen.findByText(/was cancelled and nothing was saved.*not deleted yet/);
  await act(async () => finish());
  screen.getByRole("heading", { name: "Upload a report" });
  assert.equal(server.count("previewUpload"), 0);
});

test("an error on the way can be tried again without sending the files again", async () => {
  await open();
  await choose(csv());
  server.next.validateUpload = async () => {
    throw new ApiError("Other files are being checked.", 503);
  };
  await press("Read the files");
  await screen.findByText("Other files are being checked.");
  await press("Try again");
  await screen.findByRole("heading", { name: /^Preview:/ });
  assert.deepEqual([server.count("addUploadFile"), server.count("mapUpload")], [1, 1]);
});

test("the first account is added in place, and then chosen", async () => {
  server.accounts = [];
  await open();
  assert.equal(screen.queryByLabelText(/Choose files/), null);
  await press("Add account");
  await screen.findByText("Give the account a name.");
  await userEvent.click(screen.getByRole("radio", { name: "Noon" }));
  await userEvent.type(screen.getByLabelText("Account name"), " Noon shop ");
  await press("Add account");
  await screen.findByLabelText(/Choose files/);
  assert.ok(server.calls.includes("addMarketplaceAccount noon Noon shop"));
  await choose(csv());
  await press("Read the files");
  await screen.findByRole("heading", { name: /^Preview:/ });
  assert.ok(server.calls.some((call) => call.startsWith("identifyUpload u1 new")));
});

test("with several accounts, one has to be chosen", async () => {
  server.accounts = [SHOP, { id: "noon", marketplace: "noon", display_name: "Noon shop" }];
  await open();
  await choose(csv());
  await press("Read the files");
  assert.match((await screen.findByRole("alert")).textContent!, /Choose the marketplace account first/);
  assert.equal(server.count("startUpload"), 0);
});

test("a viewer sees results and can change nothing", async () => {
  mocks.role = "viewer";
  server.files = ["sha"];
  await open();
  assert.equal(screen.queryByLabelText(/Choose files/), null);
  assert.equal(screen.queryByRole("button", { name: /Continue|Cancel/ }), null);
  cleanup();
  server.state = "processed";
  await open();
  await press(/^Show result/);
  await screen.findByRole("heading", { name: /^Saved:/ });
});

test("sample data says that nothing can be uploaded", () => {
  mocks.api = null;
  render(<FiltersProvider><Shown /><Uploads /></FiltersProvider>);
  screen.getByRole("heading", { name: "Uploads need the real backend" });
  assert.equal(screen.queryByRole("button"), null);
});

test("files are checked before they are sent", async () => {
  await open();
  await choose(csv("report.pdf"), csv(), csv());
  screen.getByText("report.pdf: Use a CSV, TSV, TXT or Excel (.xlsx) file.");
  assert.equal(within(screen.getByRole("list", { name: "Chosen files" })).getAllByRole("listitem").length, 1);

  const check = (name: string, size = 1) => checkFile({ name, size }, LIMITS);
  assert.deepEqual(check("a.XLSX"), { type: "xlsx" });
  assert.deepEqual(check("settlement.v2.txt"), { type: "csv" });
  assert.deepEqual(check("a.csv", LIMITS.max_file_bytes), { type: "csv" });
  assert.deepEqual(check("a.csv", LIMITS.max_file_bytes + 1), { problem: "This file is larger than 20 MB." });
  assert.deepEqual(check("a.csv", 0), { problem: "This file is empty." });
  assert.ok("problem" in check("scan.pdf") && "problem" in check("photo.JPG"));
  // The server looks at the content, and says what is wrong with these.
  assert.deepEqual([check("old.xls"), check("export.dat"), check("report")], [{ type: "xlsx" }, { type: "csv" }, { type: "csv" }]);
  assert.deepEqual([formatBytes(5), formatBytes(2048), formatBytes(1.5 * 1024 ** 2)], ["5 B", "2 KB", "1.5 MB"]);
});

const saidCurrency = () => server.calls.filter((call) => call.startsWith("identifyUpload")).map((call) => call.trim().split(/ +/).at(-1));
const asks = (found: Partial<CurrencyFound>) => {
  server.next.identifyUpload = async () => ({
    ...server.identification(), needs: "currency", currency: null,
    currency_found: { found: "missing", codes: [], suggested: null, note: null, is_unread: false, ...found },
  });
};
const currencyField = () => screen.getByRole<HTMLSelectElement>("combobox", { name: /^Currency of/ });

test("a report without a currency is saved only after the person has named it", async () => {
  asks({});
  await open();
  await choose(csv());
  await press("Read the files");
  await screen.findByRole("heading", { name: "Which currency are these files in?" });
  assert.equal(currencyField().value, "", "nothing is chosen for the person");
  assert.ok(screen.getByRole("button", { name: "Continue" }).hasAttribute("disabled"));
  assert.equal(server.count("previewUpload"), 0);
  await userEvent.selectOptions(currencyField(), "GBP");
  await press("Continue in GBP");
  await screen.findByRole("heading", { name: /^Preview/ });
  assert.deepEqual(saidCurrency(), ["shop", "GBP"]);
  await press("Confirm GBP and save");
  await screen.findByRole("heading", { name: /^Saved:/ });
  assert.match(server.calls.find((call) => call.startsWith("confirmUpload"))!, /"currency":"GBP"/);
});

test("files with two currencies, or an unclear sign, are asked about and never added up", async () => {
  asks({ found: "mixed", codes: ["AED", "USD"], note: "AED | USD" });
  await open();
  await choose(csv());
  await press("Read the files");
  await screen.findByText(/more than one currency: AED and USD\. The app never adds them up/);
  assert.equal(currencyField().value, "", "none of the two is preferred");
  cleanup();

  server = new Server();
  mocks.api = server.api;
  asks({ found: "unclear", codes: ["USD", "CAD"], suggested: "USD", note: "$ incl. tips", is_unread: true });
  await open();
  await choose(csv());
  await press("Read the files");
  await screen.findByText("Currency note not understood");
  screen.getByText("$ incl. tips");
  assert.equal(currencyField().value, "USD", "a suggestion, which waits for the person");
  assert.equal(server.count("confirmUpload"), 0);
});

test("the currency in the files is filled in, and saving confirms it for the whole dashboard", async () => {
  server.currency = "USD";
  await toPreview();
  assert.equal(currencyField().value, "USD");
  const converted = screen.getByRole("region", { name: "Converted" });
  within(converted).getByRole("columnheader", { name: "Amount (USD)" });
  await press("Confirm USD and save");
  await screen.findByRole("heading", { name: "Currency: USD" });
  assert.match(server.calls.find((call) => call.startsWith("confirmUpload"))!, /"currency":"USD"/);
  assert.equal(screen.getByTestId("shown").textContent, "USD");
});

test("another currency than the files name is read again before it can be saved", async () => {
  await toPreview();
  await userEvent.selectOptions(currencyField(), "SAR");
  assert.ok(screen.getByRole("button", { name: "Confirm AED and save" }).hasAttribute("disabled"), "this preview is in AED");
  await press("Read the files in SAR");
  await screen.findByRole("button", { name: "Confirm SAR and save" });
  assert.deepEqual([saidCurrency(), server.count("confirmUpload")], [["shop", "SAR"], 0]);
  screen.getByText(/The files name AED, and you chose SAR/);
});

test("a note that names no currency is shown as a hint, and stops nothing", async () => {
  server.note = "see invoice";
  await toPreview();
  screen.getByText("Currency note not understood");
  screen.getByText("see invoice");
  await press("Confirm AED and save");
  await screen.findByRole("heading", { name: /^Saved:/ });
});

test("the currency of a saved report can be changed, and the dashboard follows", async () => {
  await toResult();
  await press("Change currency");
  assert.ok(screen.getByRole("button", { name: "Choose another one" }).hasAttribute("disabled"));
  await userEvent.selectOptions(currencyField(), "EUR");
  server.next.changeCurrency = async () => { throw new ApiError("Somebody changed this currency meanwhile.", 409); };
  await press("Change to EUR");
  assert.equal((await screen.findByRole("alert")).textContent, "Somebody changed this currency meanwhile.");
  await press("Change to EUR");
  await screen.findByRole("heading", { name: "Currency: EUR" });
  assert.equal(server.calls.filter((call) => call === "changeCurrency u1 EUR AED").length, 2);
  assert.equal(screen.getByTestId("shown").textContent, "EUR");
  cleanup();

  mocks.role = "viewer";
  await toResult();
  assert.equal(screen.queryByRole("button", { name: "Change currency" }), null);
});

test("there is no Confirm when no row could be converted", async () => {
  server.next.previewUpload = async () => {
    server.state = "previewed";
    const shown = server.preview();
    return { ...shown, rows: { ...shown.rows, read: 1, converted: 0, ignored: {}, held_for_review: 1 } };
  };
  await open();
  await choose(csv());
  await press("Read the files");
  await screen.findByRole("heading", { name: "There is nothing to save" });
  assert.ok(!screen.queryByRole("button", { name: "Confirm AED and save" }));
  screen.getByText(/upload the same file again at any time/);
  await press("Cancel this upload");
  await screen.findByText(/nothing was saved/);
});

test("codes of a newer server never stop the preview", async () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  server.next.previewUpload = async () => {
    server.state = "previewed";
    const shown = JSON.parse(JSON.stringify(server.preview()));
    shown.upload.files.forEach((file: { sha256: string }) => { file.sha256 = "a".repeat(64); });
    shown.to_check_on_a_live_export = [
      { code: "brand_new_check", detail: "A check of tomorrow." }, { code: "another_one", detail: "And one more." },
    ];
    shown.held_for_review.reasons = [{ reason: "brand_new_reason", detail: "Held for a new reason.", rows: 1, amount: "1.00" }];
    shown.converted.totals = [{ line_type: "gift", lines: 1, amount: "2.00" }];
    shown.converted.statements.forEach((statement: { balance: string }) => { statement.balance = "splendid"; });
    return checkPreview(shown);
  };
  await open();
  await choose(csv());
  await press("Read the files");
  await screen.findByText("A check of tomorrow.");
  screen.getByText("And one more.");
  screen.getByText("Other lines");
  screen.getByRole("button", { name: "Confirm AED and save" });
  assert.ok(!screen.queryByText("Matches stated total"), "an unknown answer is never a match");
  const logged = warn.mock.calls.map(([text]) => JSON.parse(text));
  assert.ok(logged.some(({ field, code, used }) =>
    field === "to_check_on_a_live_export.code" && code === "brand_new_check" && used === "unknown"));
  warn.mockRestore();
});

async function toResult() {
  server.files = ["sha"];
  server.state = "processed";
  render(<FiltersProvider><Shown /><Uploads openId="u1" /></FiltersProvider>);
  return screen.findByRole("list", { name: "Held rows" });
}
async function pick(label: string, option: string) {
  await userEvent.click(screen.getByRole("combobox", { name: label }));
  await userEvent.click(await screen.findByRole("option", { name: option }));
}

test("a member says what a held row is, for all rows with that label at once", async () => {
  await toResult();
  await press("Edit value or type of row 7");
  await press("Use this");
  assert.equal(screen.getByRole("alert").textContent, "Choose what this row is.");
  await pick("What this row is", "Commission");
  await userEvent.click(screen.getByRole("checkbox", { name: "Also the other row with this label" }));
  await press("Use this");
  await screen.findByText("2 rows decided. They now count in Analytics.");
  assert.ok(server.calls.includes("decideHeldRows u1 row-7+row-8 commission "));
  assert.equal(screen.getAllByText("Decided by hand").length, 2);
  screen.getByText("2 rows waiting");
  await press("Take back the decision about row 7");
  await screen.findByText("Row 7 waits again.");
});

test("a row without an amount needs one, with its direction", async () => {
  await toResult();
  assert.equal(screen.queryByRole("button", { name: "Accept row 9 as-is" }), null, "there is nothing to accept");
  await press("Edit value or type of row 9");
  screen.getByText(/No amount in AED could be read/);
  await pick("What this row is", "Sale");
  await press("Use this");
  assert.equal(screen.getByRole("alert").textContent, "Enter an amount.");
  assert.equal(server.count("decideHeldRows"), 0);
  const amount = screen.getByRole("textbox", { name: "Amount (AED)" });
  await userEvent.type(amount, "-5");
  await press("Use this");
  assert.match(screen.getByRole("alert").textContent!, /without a minus/);
  await userEvent.clear(amount);
  await userEvent.type(amount, "1,250.5");
  await userEvent.click(screen.getByRole("radio", { name: "Lowers the payout" }));
  await press("Use this");
  await screen.findByText("Manual adjustment");
  assert.ok(server.calls.includes("decideHeldRows u1 row-9 sale -1250.50"));
});

test("a value that was read can be typed over for one row, and an unchanged one is no typed value", async () => {
  await toResult();
  await press("Edit value or type of row 7");
  await pick("What this row is", "Sale");
  const amount = screen.getByRole("textbox", { name: "Amount (AED)" });
  await userEvent.clear(amount);
  await userEvent.type(amount, "4");
  await userEvent.click(screen.getByRole("checkbox", { name: "Also the other row with this label" }));
  await press("Use this");
  assert.match(screen.getByRole("alert").textContent!, /for one row only/);
  await userEvent.click(screen.getByRole("checkbox", { name: "Also the other row with this label" }));
  await press("Use this");
  await screen.findByText("Manual adjustment");
  await press("Edit value or type of row 8");
  await pick("What this row is", "Sale");
  await userEvent.type(screen.getByRole("textbox", { name: "Amount (AED)" }), "0"); // 3.250 is a problem, so back again
  await userEvent.type(screen.getByRole("textbox", { name: "Amount (AED)" }), "{Backspace}");
  await press("Use this");
  await waitFor(() => assert.equal(server.count("decideHeldRows"), 2));
  assert.deepEqual(server.calls.filter((call) => call.startsWith("decideHeldRows")), [
    "decideHeldRows u1 row-7 sale 4.00", "decideHeldRows u1 row-8 sale ",
  ]);
});

test("a held row is accepted or skipped with one press", async () => {
  await toResult();
  const box = screen.getByRole("region", { name: "Review the held rows" });
  within(box).getByRole("heading", { name: "Do this first" });
  assert.match(box.textContent!, /Essential for us and for you — fix or confirm these items first so your audit totals, fee-reversal checks, and dispute windows aren't skewed\./);
  within(box).getByText("4 held");
  within(box).getByText("1,200 converted");
  assert.equal(within(within(box).getByRole("list", { name: "Rows to review" })).getAllByRole("listitem").length, 4);
  await press("Accept row 7 as-is");
  await screen.findByText("1 row decided. It now counts in Analytics.");
  await press("Skip row 8");
  await screen.findByText("1 row skipped.");
  assert.deepEqual(server.calls.filter((call) => call.startsWith("decideHeldRows")), [
    "decideHeldRows u1 row-7 unmapped ", "decideHeldRows u1 row-8 left_out ",
  ]);
});

test("the review box is gone once nothing waits", async () => {
  server.held = { ...server.held, waiting: 0, rows: [] };
  await toResult();
  screen.getByText("None waiting");
  assert.equal(screen.queryByRole("region", { name: "Review the held rows" }), null);
});

test("a refusal of the server stays with its row", async () => {
  await toResult();
  await press("Edit value or type of row 7");
  await pick("What this row is", "Sale");
  server.next.decideHeldRows = () => Promise.reject(new ApiError("A newer import replaced this statement.", 409));
  await press("Use this");
  assert.equal((await screen.findByRole("alert")).textContent, "A newer import replaced this statement.");
});

test("rows that nobody may change have no buttons", async () => {
  const buttons = /^(Accept|Edit|Skip) /;
  await toResult();
  assert.ok(!screen.queryByRole("button", { name: /row 10 as-is|of row 10$/ }), "only a better file or a skip");
  screen.getByRole("button", { name: "Skip row 10" });
  await press("Upload matching orders/VAT export");
  await screen.findByRole("heading", { name: "Upload a report" });
  cleanup();
  mocks.role = "viewer";
  await toResult();
  assert.ok(!screen.queryByRole("button", { name: buttons }));
  cleanup();
  mocks.role = "owner";
  server.held = { ...server.held, can_change: false };
  await toResult();
  assert.ok(!screen.queryByRole("button", { name: buttons }));
  screen.getByText(/A newer import replaced this one/);
});

/** Changes every preview from now on. */
function previews(change: (shown: Preview) => Partial<Preview>) {
  const { preview } = server;
  server.preview = () => {
    const shown = preview();
    return { ...shown, ...change(shown) };
  };
  server.api.previewUpload = (id, period) => {
    server.calls.push(["previewUpload", id, ...(period ?? [])].join(" "));
    server.state = "previewed";
    return Promise.resolve(server.preview());
  };
}
const identified = () => server.calls.filter((call) => call.startsWith("identifyUpload"));
const confirmed = () => server.calls.filter((call) => call.startsWith("confirmUpload"));

test("held rows are decided in the preview, and saved with it", async () => {
  previews((shown) => ({ held_for_review: { ...shown.held_for_review, items: [
    previewRow(7, { amount: "3.25", action: "classify" }), previewRow(8), previewRow(9, { action: "skip_only" }),
  ] } }));
  await toPreview();
  await press("Accept row 7 as-is");
  assert.equal(screen.queryByRole("button", { name: "Skip row 7" }), null);
  await press("Edit value or type of row 8");
  await pick("What this row is", "Commission");
  await userEvent.type(screen.getByRole("textbox", { name: "Amount (AED)" }), "2");
  await userEvent.click(screen.getByRole("radio", { name: "Lowers the payout" }));
  await press("Use this");
  await press("Skip row 9");
  await press("Undo the choice for row 9");
  assert.equal(server.count("decideHeldRows"), 0, "nothing is saved before Confirm");
  screen.getByText(/keeps 1 held row apart for review.*Your 2 choices are saved with it/);
  await press("Confirm AED and save");
  await screen.findByRole("heading", { name: /^Saved:/ });
  const [, , , key, ...choices] = confirmed()[0].split(" ");
  assert.match(key, /^[0-9a-f-]{36}\.[0-9a-f]{64}$/, "other choices are another request");
  assert.deepEqual(JSON.parse(choices.join(" ")), { currency: "AED", rows: [
    { file_id: "file-1", sheet_number: 1, row_number: 7, classification: "unmapped", amount: null },
    { file_id: "file-1", sheet_number: 1, row_number: 8, classification: "commission", amount: "-2.00" },
  ] });
});

test("an unknown label is converted, and can be named before it is saved", async () => {
  previews((shown) => ({ converted: { ...shown.converted, unmapped_labels: [{ label: "Eid Surprise", rows: 3, amount: "3.25" }] } }));
  await toPreview();
  const labels = within(screen.getByRole("region", { name: "Labels the app does not know" }));
  labels.getByText(/count in the payout as "Not mapped yet", never as a sale/);
  await pick("What Eid Surprise is", "Commission");
  await press("Confirm AED and save");
  await screen.findByRole("heading", { name: /^Saved:/ });
  assert.match(confirmed()[0], /{"currency":"AED","labels":\[{"label":"Eid Surprise","classification":"commission"}\]}$/);
});

test("without any held row there is no review box", async () => {
  previews((shown) => ({ rows: { ...shown.rows, held_for_review: 0 }, held_for_review: { ...shown.held_for_review, rows: 0, reasons: [], items: [] } }));
  await toPreview();
  assert.equal(screen.queryByText("Do this first"), null);
});

const column = (number: number, header: string, suggested: string | null = null, looks_like: "amount" | "text" | "empty" = "text") =>
  ({ number, header, looks_like, field: null, suggested });
const sheet = (number: number, more: Partial<ReportSheet> = {}): ReportSheet => ({
  number, name: `Tab ${number}`, is_hidden: false, rows: 10, report_type: null, suggested_report: null, is_used: false, header_row: 1,
  columns: [column(1, "Foo"), column(2, "Bar")], missing_columns: [], double_columns: [], ...more,
});

test("the columns of an unknown report are matched once by the person", async () => {
  server.next.inspectUpload = async () => {
    server.state = "inspected";
    return { upload: server.upload(), files: [{ file_id: "file-1", problem: null, sheets: [{}, {}] }] } as unknown as Inspection;
  };
  server.next.identifyUpload = async () => ({
    ...server.identification(), report_type: null, needs: "columns", files: [{ file_id: "file-1", problem: null, reports: [], sheets: [
      sheet(1, { name: "Notes", rows: 400 }),
      sheet(2, { name: "Data", suggested_report: "refund_log", columns: [
        column(1, "Order", "order_ref"), column(2, "Back", null, "amount"), column(3, "Who"), column(4, "", null, "empty"), column(5, "When", "happened_on"),
      ] }),
    ] }],
  });
  await open();
  await choose(csv());
  await press("Read the files");
  await screen.findByRole("heading", { name: "Which column is which?" });
  assert.match(screen.getByRole("combobox", { name: "Table to read" }).textContent!, /January\.csv, Data \(10 rows\)/);
  assert.equal(screen.getByRole("combobox", { name: "What this table is" }).textContent, "Refund or adjustment log");
  assert.equal(screen.getByRole("combobox", { name: "Order" }).textContent, "Order number");
  assert.equal(screen.getByRole("combobox", { name: "Who" }).textContent, "Do not use");
  screen.getByText(/1 empty column is not listed/);
  const go = screen.getByRole("button", { name: "Read with these columns" });
  assert.ok(go.hasAttribute("disabled"));
  assert.match(screen.getByRole("status").textContent!, /This report still needs:.*Amount/);
  await userEvent.click(screen.getByRole("combobox", { name: "Back" }));
  assert.ok(screen.getByRole("option", { name: "Order number" }).hasAttribute("data-disabled"), "each field once");
  await userEvent.click(screen.getByRole("option", { name: "Amount" }));
  await press("Read with these columns");
  await screen.findByRole("heading", { name: /^Preview:/ });
  const call = identified().at(-1)!;
  assert.ok(call.startsWith("identifyUpload u1 shop refund_log "));
  assert.deepEqual(JSON.parse(call.slice(call.indexOf("["))), [
    { file_id: "file-1", sheet_number: 1, is_used: false, columns: null },
    { file_id: "file-1", sheet_number: 2, is_used: true, columns: { 1: "order_ref", 2: "amount", 5: "happened_on" } },
  ]);
});

test("a report that is already saved can be replaced", async () => {
  server.next.identifyUpload = async () => ({
    ...server.identification(), needs: "replace",
    files: [{ file_id: "file-1", problem: { code: "already_processed", detail: "It was already saved." }, sheets: [], reports: ["amazon_ae_settlement_v2"] }],
  });
  await open();
  await choose(csv());
  await press("Read the files");
  await screen.findByRole("heading", { name: "This was saved before" });
  screen.getByText("It was already saved.");
  await press("Replace / rebuild anyway");
  await screen.findByRole("heading", { name: /^Preview:/ });
  assert.match(identified().at(-1)!, / replace$/);
  assert.equal(server.count("addUploadFile"), 1);
});

test("rows without any date ask for the period", async () => {
  previews(() => ({}));
  const { previewUpload } = server.api;
  server.api.previewUpload = async (id, period) => {
    const shown = await previewUpload(id, period);
    if (period) return shown;
    server.state = "validated";
    return { ...shown, upload: server.upload(), needs_period: true, preview_fingerprint: null };
  };
  await toPreview();
  screen.getByRole("heading", { name: "Which dates is this for?" });
  assert.ok(!screen.queryByRole("button", { name: "Confirm AED and save" }));
  const [first, last] = [screen.getByLabelText("First day"), screen.getByLabelText("Last day")];
  await userEvent.type(first, "2026-01-14");
  await userEvent.type(last, "2026-01-01");
  screen.getByText("The last day is before the first day.");
  await userEvent.clear(last);
  await userEvent.type(last, "2026-01-31");
  await press("Use these dates");
  await screen.findByRole("heading", { name: "Save this?" });
  assert.equal(server.calls.at(-1), "previewUpload u1 2026-01-14 2026-01-31");
});

/** The next upload is a new one. */
const fresh = () => {
  const { startUpload } = server.api;
  server.api.startUpload = () => {
    server.files = [];
    return startUpload();
  };
};

test("dates that can be read in two ways are read the other way on request", async () => {
  previews(() => ({ file_notes: identified().at(-1)!.includes("month-first") ? [] : [
    { file_id: "file-1", code: "day_first", detail: "01/02/2026 was read as 1 February." },
  ] }));
  fresh();
  await toPreview();
  await press("Read the month first: January.csv");
  await waitFor(() => assert.ok(!screen.queryByText(/was read as 1 February/)));
  await screen.findByRole("heading", { name: /^Preview:/ });
  assert.match(identified().at(-1)!, / month-first$/);
  assert.deepEqual([server.count("startUpload"), server.count("cancelUpload")], [2, 1]);
});

test("another tab of the file can be read instead", async () => {
  fresh();
  await toPreview();
  await press("Read this tab instead: Orders");
  await waitFor(() => assert.equal(identified().length, 2));
  await screen.findByRole("heading", { name: /^Preview:/ });
  const call = identified()[1];
  assert.ok(call.startsWith("identifyUpload u1 shop amazon_ae_all_orders "));
  assert.deepEqual(JSON.parse(call.slice(call.indexOf("["))).at(-1), { file_id: "file-1", sheet_number: 2, is_used: true, columns: null });
});

test("a file that was left out can go on by itself, and one that was saved can be replaced", async () => {
  let code: "unknown_report" | "already_processed" = "unknown_report";
  previews((shown) => ({ upload: { ...shown.upload, files: shown.upload.files.map((file, index) =>
    index === 1 ? { ...file, refused_code: code } : file) } }));
  fresh();
  await open();
  await choose(csv("one.csv"), csv("two.csv"));
  await press("Read the files");
  await screen.findByRole("heading", { name: /^Preview:/ });
  await press("Match its columns: two.csv");
  await waitFor(() => assert.equal(identified().length, 2));
  await screen.findByRole("heading", { name: /^Preview:/ });
  assert.deepEqual([server.files, server.count("cancelUpload")], [["sha-two.csv"], 0], "the first preview waits in the list");
  cleanup();

  code = "already_processed";
  await open();
  await choose(csv("one.csv"), csv("two.csv"));
  await press("Read the files");
  await screen.findByRole("heading", { name: /^Preview:/ });
  await press("Replace anyway: two.csv");
  await waitFor(() => assert.equal(identified().length, 4));
  await screen.findByRole("heading", { name: /^Preview:/ });
  assert.deepEqual(server.files, ["sha-one.csv", "sha-two.csv"]);
  assert.match(identified().at(-1)!, / replace$/);
});

const SIDE = { converted_rows: 4, converted_amount: "82.50", waiting_rows: 3, waiting_amount: "1.25", manual_rows: 1, manual_amount: "3.25" };
const CONFLICT: DecisionReview = {
  decision_id: "d-1", fate: "conflict", follows_report: false, statement_ref: "S-1", row_number: 7, label: "Eid Surprise",
  order_ref: null, kind: "classification", classification: "reimbursements", amount: "3.25",
  report: [{ classification: "sale", amount: "3.25" }],
};
async function toRebuild(changes_nothing: boolean, decisions: DecisionReview[]) {
  server.next.previewUpload = async () => {
    server.state = "previewed";
    const rebuild = { replaced_uploads: ["u0"], prior_currencies: ["AED"], prior: SIDE, rebuilt: { ...SIDE, converted_rows: 5 }, changes_nothing };
    return { ...server.preview(), rebuild, decisions };
  };
  await toPreview();
}

test("a rebuild shows both readings, and a conflict is the person's choice", async () => {
  await toRebuild(false, [CONFLICT, { ...CONFLICT, decision_id: "d-2", fate: "kept", row_number: 8, report: [] }]);
  const table = screen.getByRole("table", { name: "Before and after the rebuild" });
  assert.match(within(table).getAllByRole("row")[1].textContent!, /Converted4.*82\.505.*82\.50/);
  const region = screen.getByRole("region", { name: "Earlier decisions by hand" });
  within(region).getByText("Conflict");
  within(region).getByText("Kept");
  const mine = within(region).getByRole("radio", { name: "Keep the decision" });
  assert.equal(mine.getAttribute("aria-checked"), "true", "the member's decision goes first");
  await userEvent.click(within(region).getByRole("radio", { name: "Use the report" }));
  screen.getByText(/For 1 row the report takes the place of the earlier decision/);
  await press("Confirm AED and save");
  await screen.findByRole("heading", { name: /^Saved:/ });
  assert.match(server.calls.find((call) => call.startsWith("confirmUpload"))!, / {"currency":"AED","useReport":\["d-1"\]}$/);
});

test("a rebuild that changes nothing is saved only if the person says so", async () => {
  await toRebuild(true, [CONFLICT]);
  screen.getByRole("heading", { name: "Save it again?" });
  assert.ok(!screen.queryByRole("button", { name: "Confirm AED and save" }));
  await userEvent.click(screen.getByRole("radio", { name: "Use the report" }));
  screen.getByRole("button", { name: "Confirm AED and save" });
  await userEvent.click(screen.getByRole("radio", { name: "Keep the decision" }));
  await press("Replace / rebuild anyway");
  await screen.findByRole("heading", { name: /^Saved:/ });
  assert.match(confirmed()[0], / {"currency":"AED","rebuildAnyway":true}$/);
});

test("files that hold two reports can be saved one after the other", async () => {
  await toPreview();
  await press("Confirm AED and save");
  await screen.findByRole("heading", { name: "These files hold more" });
  server.state = "uploaded";
  server.files = [];
  await press("Read the Amazon.ae all orders report");
  await screen.findByRole("heading", { name: /^Preview:/ });
  assert.equal(server.count("startUpload"), 2);
  assert.equal(server.count("addUploadFile"), 2, "the same file goes into a new upload");
  assert.ok(server.calls.includes("identifyUpload u1 shop amazon_ae_all_orders"));
  assert.equal(server.count("confirmUpload"), 1, "the next one is only shown");
});

test("a file that was set aside and a list are named for what they are", async () => {
  const { preview } = server;
  server.preview = () => {
    const body = preview();
    body.upload.files.push({ ...body.upload.files[0], id: "file-2", sha256: "other", refused_code: "already_processed" });
    body.file_notes = [{ file_id: "file-1", code: "letters_lost", detail: "Some letters could not be read." }];
    body.converted = { ...body.converted, side_records: [
      { kind: "refund", state: "pending", rows: 2, amount: "-100.00", rows_without_amount: 1 },
      { kind: "return", state: "done", rows: 4, amount: "0.00", rows_without_amount: 4 },
    ] };
    body.replaces = { ...body.replaces, side_records: 3 };
    return body;
  };
  server.api.previewUpload = async () => {
    server.state = "previewed";
    return server.preview();
  };
  await toPreview();
  const notes = screen.getByRole("region", { name: "About these files" });
  assert.match(notes.textContent!, /File 2 was set aside, and nothing of it is used\. This report was already saved\./);
  assert.match(notes.textContent!, /January\.csv: Some letters could not be read\./);
  const records = within(screen.getByRole("region", { name: "Converted records of this list" }));
  records.getByText("Waiting");
  records.getByText("−100.00");
  assert.equal(records.getAllByText("Not stated").length, 1, "no amount is not zero");
  screen.getByText(/includes 3 records of an earlier list/);
});

test("files that cannot be used are a list inside the alert, and a long name can be read in full", async () => {
  await open();
  const long = `${"settlement-".repeat(12)}december.csv`;
  await choose(new File(["x"], "photo.png"), new File([], "empty.csv"), new File(["a,b"], long));
  const items = within(screen.getByRole("alert")).getAllByRole("listitem");
  assert.deepEqual(items.map((item) => item.textContent!.split(":")[0]), ["photo.png", "empty.csv"]);
  assert.equal(screen.getByText(long).title, long);
});

test("a rebuild in another currency says so, and shows each reading in its own", async () => {
  server.currency = "USD";
  await toRebuild(false, []);
  screen.getByText("The currency changes from AED to USD.");
  const [before, now] = within(screen.getByRole("table", { name: "Before and after the rebuild" })).getAllByRole("row")[1].querySelectorAll("data");
  assert.match(before.textContent!, /^AED/);
  assert.match(now.textContent!, /^USD/);
});

// Start over: the two controls at the end of the page

/** The list holds one upload in this state. */
function listed(state: UploadState) {
  server.files = ["sha-January.csv"];
  server.state = state;
}
const dialog = () => within(screen.getByRole("dialog"));

test("a saved report is reset only after a yes, and the page says how to save it again", async () => {
  listed("processed");
  await open();
  await press("Reset saved state");
  dialog().getByRole("heading", { name: "Reset this saved report?" });
  dialog().getByText(/You need its files again/);
  await press("Keep it");
  assert.equal(server.count("resetUpload"), 0);

  await press("Reset saved state");
  server.next.resetUpload = async () => { throw new ApiError("This upload changed meanwhile.", 409); };
  await press("Reset report");
  await dialog().findByText("This upload changed meanwhile.");
  await press("Reset report");
  await screen.findByText(/was reset and counts nowhere\. Choose its files again/);
  assert.deepEqual(server.calls.filter((call) => call.startsWith("reset")), ["resetUpload u1 true", "resetUpload u1 true"]);
  await screen.findByText("Reset, counts nowhere");
  screen.getByText("No upload has anything to reset.");
  assert.equal(screen.getByRole("button", { name: "Reset saved state" }).hasAttribute("disabled"), true);

  // The same file goes the whole way again
  await choose(csv());
  await press("Read the files");
  await press(await screen.findByRole("button", { name: /^Confirm AED and save/ }).then((button) => button.textContent!));
  await waitFor(() => assert.equal(server.count("confirmUpload"), 1));
});

test("an upload that is not saved yet goes back to its files", async () => {
  listed("previewed");
  await open();
  await press("Reset saved state");
  dialog().getByRole("heading", { name: "Reset this upload?" });
  dialog().getByText(/Nothing of it was saved/);
  await press("Reset upload");
  await screen.findByText(/Press Continue under Earlier uploads/);
  assert.ok(server.calls.includes("resetUpload u1 false"));
});

test("the history is cleared only after the numbers were seen and the word was typed", async () => {
  listed("processed");
  await open();
  await userEvent.selectOptions(screen.getByLabelText("History to clear"), "shop");
  await press("Clear saved history");
  await dialog().findByText(/1 saved report with all rows and figures, and 2 other entries/);
  dialog().getByText("2 decisions made by hand on held rows");
  dialog().getByText(/cannot be undone/);
  dialog().getByText(/5 years for VAT and 7 years for Corporate Tax/);
  const button = () => dialog().getByRole("button", { name: "Delete for good" });
  assert.equal(button().hasAttribute("disabled"), true);
  await userEvent.type(dialog().getByLabelText("Type CLEAR to confirm"), "clear{Enter}");
  assert.equal(server.count("clearHistory"), 0, "the word is exact");

  // Somebody saved something meanwhile: the new number has to be seen and confirmed again
  const field = dialog().getByLabelText<HTMLInputElement>("Type CLEAR to confirm");
  await userEvent.clear(field);
  await userEvent.type(field, "CLEAR");
  server.next.clearHistory = async () => { throw new ApiError("The history changed meanwhile. Nothing was deleted.", 409); };
  server.history = { ...server.history, uploads: 4, saved_reports: 2 };
  await userEvent.click(button());
  await dialog().findByText(/2 saved reports/);
  dialog().getByText(/Nothing was deleted/);
  assert.equal(field.value, "");
  await userEvent.type(field, "CLEAR");
  await userEvent.click(button());
  await screen.findByText(/was cleared: 2 saved reports deleted\. You can upload the same files again\./);
  assert.deepEqual(server.calls.filter((call) => call.startsWith("clearHistory")), ["clearHistory shop 3", "clearHistory shop 4"]);
  await screen.findByText("Nothing was uploaded yet.");
});

test("an empty history cannot be cleared", async () => {
  server.history = { uploads: 0, saved_reports: 0, decisions: 0, confirmed_payouts: 0 };
  await open();
  await press("Clear saved history");
  await dialog().findByText("There is no saved history here.");
  assert.equal(dialog().getByLabelText("Type CLEAR to confirm").hasAttribute("disabled"), true);
});

test.each([["accountant", true], ["viewer", false]])("an %s cannot clear the history", async (role, mayReset) => {
  mocks.role = role;
  listed("processed");
  await open();
  assert.equal(screen.queryByRole("button", { name: "Clear saved history" }), null);
  assert.equal(screen.queryByRole("button", { name: "Reset saved state" }) !== null, mayReset);
});
