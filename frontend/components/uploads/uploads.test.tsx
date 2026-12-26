// @vitest-environment jsdom
import assert from "node:assert/strict";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MotionGlobalConfig } from "framer-motion";
import { afterEach, beforeEach, test, vi } from "vitest";
import type { UploadsApi } from "@/lib/api";
import type { DecisionReview, HeldRows, HeldRowState, Identification, Inspection, MarketplaceAccount, Preview, Reading, Upload, UploadState } from "@/lib/types";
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
import { Uploads } from "./uploads";

const SHOP: MarketplaceAccount = { id: "shop", marketplace: "amazon_ae", display_name: "Main shop" };
const LIMITS = { max_file_bytes: 20 * 1024 ** 2, max_files: 10, file_types: ["csv", "xlsx"] as ("csv" | "xlsx")[] };

const reading: Reading = {
  marketplace_account_id: "shop", report_type: "amazon_ae_settlement_v2",
  rows: { read: 1204, converted: 1200, ignored: { statement_header: 1 }, held_for_review: 3 },
  converted: {
    totals: [{ line_type: "sale", lines: 1200, amount: "90071992547409.93" }],
    statements: [{
      statement_ref: "S-1", period_start: "2026-01-01", period_end: "2026-01-14", period_is_from_rows: false, rows_without_date: 2, unclear: [],
      totals: [], held_amount: "3.25", read_total: "103.25", stated_total: null, difference: null, balance: "not_possible",
    }],
    payouts: [], orders: null, side_records: [],
  },
  file_notes: [],
  held_for_review: {
    rows: 3, amount: "3.25",
    reasons: [{ reason: "unknown_line_type", detail: "The app does not know this label.", rows: 3, amount: "3.25" }],
    unknown_labels: [{ label: "Eid Surprise", rows: 3, amount: "3.25" }],
    items: [{
      file_id: "file-1", sheet: null, row_number: 7, reason: "unknown_line_type", detail: "The app does not know this label.",
      label: "Eid Surprise", order_ref: "404-1", amount: null,
    }],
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
  calls: string[] = [];
  /** Replaces the answer of a call, once. */
  next: Partial<Record<keyof UploadsApi, () => Promise<unknown>>> = {};
  accounts = [SHOP];
  held: HeldRows = {
    can_change: true, waiting: 4, decided: 0, rows: [heldRow(7), heldRow(8), heldRow(9, { amount: null, action: "adjust", label: "Principal" }),
      heldRow(10, { action: "upload_again", choices: [], label: "Nowhere" })],
  };

  upload = (): Upload => ({
    id: "u1", state: this.state, failure_code: null, report_type: null, created_at: "2026-12-24T12:00:00Z",
    files: this.files.map((sha256, index) => ({
      id: `file-${index + 1}`, file_type: "csv", size_bytes: 5, sha256, created_at: "2026-12-24T12:00:00Z",
      raw_expires_at: "2026-12-25T12:00:00Z", raw_deleted_at: this.deleted ? "2026-12-24T12:01:00Z" : null, refused_code: null,
    })),
  });

  preview = (): Preview => ({
    ...reading, upload: this.upload(), problems: {}, preview_fingerprint: "print",
    replaces: { statements: [{ statement_ref: "S-1", lines: 9, total: "50.00" }], order_lines: 0, side_records: 0 }, rebuild: null, decisions: [],
    dropped_columns: [{ file_id: "file-1", sheet: null, headers: ["ship-city"] }],
    missing_columns: [{ file_id: "file-1", sheet: null, headers: ["sku"] }],
    unused_sheets: [{ file_id: "file-1", sheet: "Orders", report_type: "amazon_ae_all_orders" }],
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
    identifyUpload: (id, { accountId, report, currency }) =>
      this.answer("identifyUpload", [id, accountId, report, ...(currency ? [currency] : [])], this.to("identified", this.identification)),
    mapUpload: (id) => this.answer("mapUpload", [id], this.to("mapped", this.identification)),
    validateUpload: (id) => this.answer("validateUpload", [id], this.to("validated", () => ({
      ...reading, upload: this.upload(), problems: {},
    }))),
    previewUpload: (id) => this.answer("previewUpload", [id], this.to("previewed", this.preview)),
    confirmUpload: (id, print, key, useReport) => this.answer("confirmUpload", [id, print, key, ...useReport], this.to("processed", this.result)),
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
    cancelUpload: (id) => this.answer("cancelUpload", [id], this.to("cancelled", this.upload)),
  };
  identification = (): Identification => ({
    upload: this.upload(), marketplace_account_id: "shop", report_type: "amazon_ae_settlement_v2", needs_currency: false, files: [],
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

const csv = (name = "January.csv") => new File(["a,b\n1"], name, { type: "text/csv" });
const press = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));
async function open() {
  render(<Uploads />);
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
  within(held).getByText("Eid Surprise");
  within(held).getByText("The app does not know this label.");

  const balance = screen.getAllByRole("region", { name: "FeeDiff: the file against the payout" })[0];
  within(balance).getByText("Cannot be checked");
  assert.match(balance.textContent!, /2 rows have no date, so only the statement period is known/);
  within(balance).getByText(/that is not a pass/);
  assert.equal(screen.queryByText("Matches stated total"), null);

  screen.getByText("Saving this replaces earlier imports");
  screen.getByText("ship-city", { exact: false });
  screen.getByText("sku", { exact: false, selector: "li" });
  screen.getByText(/all orders report\. Each upload saves one report, so this one can follow after it/);
  screen.getByText("How real exports write dates.");
  screen.getByText("The first 1 of 3.");
  screen.getByText("Unreadable");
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
  await press("Confirm and save");
  await screen.findByText(/nothing is saved twice/);
  server.deleted = true;
  await press("Confirm and save");
  await screen.findByRole("heading", { name: /^Saved:/ });
  screen.getByText(/The raw files were deleted\./);
  screen.getByText(/25 Dec 2026, 01:30 UAE time/);
  const [first, second] = server.calls.filter((call) => call.startsWith("confirmUpload"));
  assert.match(first, /^confirmUpload u1 print [0-9a-f-]{36}$/);
  assert.equal(second, first);
});

test("a double click confirms once", async () => {
  await toPreview();
  let finish = () => {};
  server.next.confirmUpload = () => new Promise((resolve) => {
    finish = () => resolve(server.result());
  });
  await userEvent.dblClick(screen.getByRole("button", { name: "Confirm and save" }));
  assert.equal(server.count("confirmUpload"), 1);
  await act(async () => finish());
  await screen.findByRole("heading", { name: /^Saved:/ });
  screen.getByText(/not deleted yet/);
});

test("a file that the server refuses can be removed, and the rest is sent again", async () => {
  await open();
  await choose(csv("good.csv"), csv("bad.csv"));
  const add = server.api.addUploadFile;
  server.api.addUploadFile = (id, file, type, signal) =>
    (file as File).name === "bad.csv" ? Promise.reject(new ApiError("This is not a CSV file.", 422)) : add(id, file, type, signal);
  await press("Read the files");
  await screen.findByText("Not accepted: This is not a CSV file.");
  assert.equal(server.count("inspectUpload"), 0);
  await press("Remove bad.csv");
  await waitFor(() => assert.equal(server.count("cancelUpload"), 1));
  await press("Read the files");
  await screen.findByRole("heading", { name: /^Preview:/ });
  assert.equal(server.count("startUpload"), 2);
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
        { file_id: "file-1", problem: null, sheets: [] },
        { file_id: "file-2", problem: { code: "has_macros", detail: "This file has macros." }, sheets: [] },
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
  render(<Uploads />);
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

test("a report without a currency is saved only after the person has named it", async () => {
  server.next.identifyUpload = async () => ({ ...server.identification(), needs_currency: true });
  await open();
  await choose(csv());
  await press("Read the files");
  await screen.findByRole("heading", { name: "One question about these files" });
  const go = screen.getByRole("button", { name: "Continue" });
  assert.ok(go.hasAttribute("disabled"));
  await userEvent.click(screen.getByRole("checkbox", { name: /Every amount in these files is in AED/ }));
  await press("Continue");
  await screen.findByRole("heading", { name: /^Preview/ });
  assert.deepEqual(server.calls.filter((call) => call.startsWith("identifyUpload")).map((call) => call.trim().split(/ +/).at(-1)), ["shop", "AED"]);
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
  assert.ok(!screen.queryByRole("button", { name: "Confirm and save" }));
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
  screen.getByRole("button", { name: "Confirm and save" });
  assert.ok(!screen.queryByText("Matches stated total"), "an unknown answer is never a match");
  const logged = warn.mock.calls.map(([text]) => JSON.parse(text));
  assert.ok(logged.some(({ field, code, used }) =>
    field === "to_check_on_a_live_export.code" && code === "brand_new_check" && used === "unknown"));
  warn.mockRestore();
});

async function toResult() {
  server.files = ["sha"];
  server.state = "processed";
  render(<Uploads openId="u1" />);
  return screen.findByRole("list", { name: "Held rows" });
}
async function pick(label: string, option: string) {
  await userEvent.click(screen.getByRole("combobox", { name: label }));
  await userEvent.click(await screen.findByRole("option", { name: option }));
}

test("a member says what a held row is, for all rows with that label at once", async () => {
  await toResult();
  await press("Say what row 7 is");
  await press("Save the decision");
  assert.equal(screen.getByRole("alert").textContent, "Choose what this row is.");
  await pick("What this row is", "Commission");
  await userEvent.click(screen.getByRole("checkbox", { name: "Also the other row with this label" }));
  await press("Save the decision");
  await screen.findByText("2 rows decided. They now count in Analytics.");
  assert.ok(server.calls.includes("decideHeldRows u1 row-7+row-8 commission "));
  assert.equal(screen.getAllByText("Decided by hand").length, 2);
  screen.getByText("2 rows waiting");
  await press("Take back the decision about row 7");
  await screen.findByText("Row 7 waits again.");
});

test("a row without an amount needs a manual adjustment, with its direction", async () => {
  await toResult();
  await press("Say what row 9 is");
  screen.getByText(/cannot simply be marked as resolved/);
  await pick("What this row is", "Sale");
  await press("Save the decision");
  assert.equal(screen.getByRole("alert").textContent, "Enter an amount.");
  assert.equal(server.count("decideHeldRows"), 0);
  await userEvent.type(screen.getByRole("textbox", { name: "Amount (AED)" }), "1,250.5");
  await userEvent.click(screen.getByRole("radio", { name: "Lowers the payout" }));
  await press("Save the decision");
  await screen.findByText("Manual adjustment");
  assert.ok(server.calls.includes("decideHeldRows u1 row-9 sale -1250.50"));
});

test("a refusal of the server stays with its row", async () => {
  await toResult();
  await press("Say what row 7 is");
  await pick("What this row is", "Sale");
  server.next.decideHeldRows = () => Promise.reject(new ApiError("A newer import replaced this statement.", 409));
  await press("Save the decision");
  assert.equal((await screen.findByRole("alert")).textContent, "A newer import replaced this statement.");
  screen.getByRole("form", { name: "Decide about row 7" });
});

test("rows that nobody may change have no buttons", async () => {
  const list = await toResult();
  within(list).getByText(/Upload the same file again to have it read/);
  assert.ok(!screen.queryByRole("button", { name: "Say what row 10 is" }));
  cleanup();
  mocks.role = "viewer";
  await toResult();
  assert.ok(!screen.queryByRole("button", { name: /Say what row/ }));
  cleanup();
  mocks.role = "owner";
  server.held = { ...server.held, can_change: false };
  await toResult();
  assert.ok(!screen.queryByRole("button", { name: /Say what row/ }));
  screen.getByText(/A newer import replaced this one/);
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
    const rebuild = { replaced_uploads: ["u0"], prior: SIDE, rebuilt: { ...SIDE, converted_rows: 5 }, changes_nothing };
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
  await press("Confirm and save");
  await screen.findByRole("heading", { name: /^Saved:/ });
  assert.match(server.calls.find((call) => call.startsWith("confirmUpload"))!, / d-1$/);
});

test("a rebuild that changes nothing cannot be saved, unless a conflict is settled", async () => {
  await toRebuild(true, [CONFLICT]);
  screen.getByRole("heading", { name: "There is nothing to save" });
  assert.ok(!screen.queryByRole("button", { name: "Confirm and save" }));
  await userEvent.click(screen.getByRole("radio", { name: "Use the report" }));
  screen.getByRole("button", { name: "Confirm and save" });
});

test("files that hold two reports can be saved one after the other", async () => {
  await toPreview();
  await press("Confirm and save");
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
