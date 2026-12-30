// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MotionGlobalConfig } from "framer-motion";
import { afterEach, beforeEach, test, vi } from "vitest";
import type { UploadsApi } from "@/lib/api";
import type { Identification, ImportResult, Preview, Reading, ReportType, Upload, UploadState } from "@/lib/types";

const mocks = vi.hoisted(() => ({ api: null as unknown }));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  get uploadsApi() {
    return mocks.api;
  },
}));
vi.mock("@/components/session/session-provider", () => ({ useSession: () => ({ organization: { role: "owner" } }) }));

import { ApiError } from "@/lib/api";
import { FiltersProvider } from "@/components/layout/filters-provider";
import { Uploads } from "./uploads";

/** Several uploads at once. A file is named after the reports in it, such as "noon_orders+product_costs.xlsx". */
class Server {
  uploads: { id: string; state: UploadState; names: string[]; kind: ReportType | null }[] = [];
  confirmed: string[] = [];
  asked: string[] = [];
  /** What is special about the upload of a report. */
  preview: Partial<Record<ReportType, Partial<Preview>>> = {};
  saved = new Set<ReportType>();
  failing = new Set<ReportType>();

  private of = (id: string) => this.uploads.find((upload) => upload.id === id)!;
  private shown = ({ id, state, names }: Server["uploads"][number]): Upload => ({
    id, state, failure_code: null, report_type: null, created_at: "2026-12-30T08:00:00Z",
    files: names.map((name, index) => ({
      id: `${id}-${index}`, file_type: "xlsx", size_bytes: 5, sha256: name, created_at: "2026-12-30T08:00:00Z",
      raw_expires_at: "2026-12-31T08:00:00Z", raw_deleted_at: null, refused_code: null,
    })),
  });
  private kinds = (name: string) => (name.startsWith("unknown") ? [] : name.split(".")[0].split("+")) as ReportType[];
  private identification = (id: string, needs: Identification["needs"]): Identification => {
    const upload = this.of(id);
    return {
      upload: this.shown(upload), marketplace_account_id: "shop", report_type: upload.kind, needs,
      files: upload.names.map((name, index) => {
        const reports = this.kinds(name);
        return {
          file_id: `${id}-${index}`, sheets: [], reports,
          problem: reports.length === 0 ? { code: "unknown_report", detail: "No known report." } : null,
        };
      }),
    };
  };
  private reading = (id: string): Reading => ({
    marketplace_account_id: "shop", report_type: this.of(id).kind!, rows: { read: 9, converted: 9, ignored: {}, held_for_review: 0 },
    converted: { totals: [], statements: [], payouts: [], orders: null, side_records: [], costs: null, unmapped_labels: [] },
    file_notes: [], held_for_review: { rows: 0, amount: "0.00", reasons: [], items: [] }, to_check_on_a_live_export: [],
  });
  private to = (id: string, state: UploadState) => {
    this.of(id).state = state;
  };

  api = {
    listUploads: async () => ({ uploads: [], limits: { max_file_bytes: 1000, max_files: 20, file_types: ["csv", "xlsx"] } }),
    listMarketplaceAccounts: async () => [{ id: "shop", marketplace: "noon", display_name: "Main shop" }],
    startUpload: async () => {
      this.uploads.push({ id: `u${this.uploads.length + 1}`, state: "uploaded", names: [], kind: null });
      return this.shown(this.uploads.at(-1)!);
    },
    addUploadFile: async (id: string, file: File) => {
      this.of(id).names.push(file.name);
      return this.shown(this.of(id)).files.at(-1)!;
    },
    getUpload: async (id: string) => this.shown(this.of(id)),
    inspectUpload: async (id: string) => {
      this.to(id, "inspected");
      return { upload: this.shown(this.of(id)), files: [] };
    },
    identifyUpload: async (id: string, { report, replace }: { report?: ReportType; replace?: boolean }) => {
      const upload = this.of(id);
      upload.kind = report ?? upload.names.flatMap(this.kinds)[0] ?? null;
      this.asked.push(`${upload.kind}: ${upload.names.join(", ")}`);
      if (!upload.kind) return this.identification(id, "columns");
      if (this.saved.has(upload.kind) && !replace) return this.identification(id, "replace");
      this.to(id, "identified");
      return this.identification(id, null);
    },
    mapUpload: async (id: string) => {
      this.to(id, "mapped");
      return this.identification(id, null);
    },
    validateUpload: async (id: string) => {
      this.to(id, "validated");
      return { ...this.reading(id), upload: this.shown(this.of(id)), problems: {} };
    },
    previewUpload: async (id: string): Promise<Preview> => {
      this.to(id, "previewed");
      return {
        ...this.reading(id), upload: this.shown(this.of(id)), problems: {}, preview_fingerprint: `print-${id}`, needs_period: false,
        can_repeat: false, replaces: { statements: [], order_lines: 0, side_records: 0 }, rebuild: null, decisions: [],
        dropped_columns: [], missing_columns: [], unused_sheets: [], seller: { found: [], known: [], is_other: false },
        ...this.preview[this.of(id).kind!],
      };
    },
    confirmUpload: async (id: string, print: string, _key: string, choices: object): Promise<ImportResult> => {
      const kind = this.of(id).kind!;
      if (this.failing.delete(kind)) throw new ApiError("The server is busy.", 503);
      this.confirmed.push([kind, print, ...Object.keys(choices)].join(" "));
      this.to(id, "processed");
      return {
        ...this.reading(id), upload: this.shown(this.of(id)), confirmed_at: "2026-12-30T08:05:00Z",
        replaced: { statements: [], order_lines: 0, side_records: 0 }, rebuild: null, decisions: [],
      };
    },
    cancelUpload: async (id: string) => {
      this.to(id, "cancelled");
      return this.shown(this.of(id));
    },
  } as unknown as UploadsApi;
}

let server: Server;
beforeEach(() => {
  MotionGlobalConfig.skipAnimations = true;
  Element.prototype.scrollIntoView = () => {};
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  server = new Server();
  mocks.api = server.api;
});
afterEach(cleanup);

const press = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));
const row = (title: string) => within(screen.getByRole("heading", { name: title }).closest("li")!);
async function drop(...names: string[]) {
  render(<FiltersProvider><Uploads /></FiltersProvider>);
  const files = names.map((name) => new File(["x"], name));
  await userEvent.upload(await screen.findByLabelText(/Choose files/), files, { applyAccept: false });
  await press("Read the files");
}

test("every report of one drop of files is read and saved as its own", async () => {
  await drop("noon_statement_detail.xlsx", "bank_statement+noon_orders.xlsx", "product_costs.xlsx");
  await screen.findByRole("heading", { name: "4 reports in these files" });
  await screen.findByRole("button", { name: "Save all 4" });
  assert.deepEqual(server.asked, [
    "noon_statement_detail: noon_statement_detail.xlsx, bank_statement+noon_orders.xlsx, product_costs.xlsx",
    "bank_statement: bank_statement+noon_orders.xlsx",
    "noon_orders: bank_statement+noon_orders.xlsx",
    "product_costs: product_costs.xlsx",
  ]);
  assert.deepEqual(server.confirmed, [], "nothing is saved before the person says so");
  await press("Save all 4");
  await screen.findByText("Everything that was ready is saved.");
  assert.deepEqual(server.confirmed, [
    "noon_statement_detail print-u1", "bank_statement print-u2", "noon_orders print-u3", "product_costs print-u4",
  ]);
  screen.getByRole("link", { name: "See how they match, on Payouts" });
});

test("a single report goes to its preview as before", async () => {
  await drop("noon_statement_detail.xlsx");
  await screen.findByRole("heading", { name: /^Preview:/ });
  assert.equal(screen.queryByText(/reports in these files/), null);
});

test("an unknown file is asked about, and the others do not wait for it", async () => {
  await drop("noon_statement_detail.xlsx", "unknown.xlsx");
  await screen.findByText("The app does not know this layout yet.");
  await press("Save this report");
  await screen.findByText("Everything that was ready is saved.");
  await press("Match columns: A file that the app does not know yet");
  await screen.findByRole("heading", { name: "Which column is which?" });
  await press("All reports in these files");
  row("Noon statement detail report").getByText("Saved");
});

test("what is saved already changes nothing, and can still be replaced", async () => {
  server.saved.add("bank_statement");
  await drop("noon_statement_detail.xlsx", "bank_statement.xlsx");
  await screen.findByRole("button", { name: "Save this report" });
  row("Bank statement").getByText("Already saved");
  await press("Read again: Bank statement");
  await press("Replace / rebuild anyway");
  await screen.findByRole("heading", { name: "Preview: Bank statement" });
  await press("Confirm and save");
  await screen.findByRole("heading", { name: "2 reports in these files" });
  row("Bank statement").getByText("Saved");
  row("Noon statement detail report").getByText("Ready to save");
});

test("a report of another seller is never saved with the others", async () => {
  server.preview.noon_orders = { seller: { found: ["777"], known: ["999001"], is_other: true } };
  await drop("noon_statement_detail.xlsx", "noon_orders.xlsx");
  await press((await screen.findByRole("button", { name: "Save this report" })).textContent!);
  await screen.findByText("Everything that was ready is saved.");
  assert.deepEqual(server.confirmed, ["noon_statement_detail print-u1"]);
  await press("Decide: Noon orders export");
  screen.getByRole("heading", { name: "Is this the right account?" });
  assert.ok((screen.getByRole("button", { name: "Confirm and save" }) as HTMLButtonElement).disabled);
  await userEvent.click(screen.getByRole("checkbox"));
  await press("Confirm and save");
  await waitFor(() => assert.equal(server.confirmed.at(-1), "noon_orders print-u2 otherSeller"));
});

test("a report that fails to save says so, and the others are saved", async () => {
  server.failing.add("noon_statement_detail");
  await drop("noon_statement_detail.xlsx", "bank_statement.xlsx");
  await press((await screen.findByRole("button", { name: "Save all 2" })).textContent!);
  await screen.findByText("It was not saved. The server is busy.");
  row("Bank statement").getByText("Saved");
  await press("Try again: Noon statement detail report");
  await press((await screen.findByRole("button", { name: "Confirm and save" })).textContent!);
  await waitFor(() => assert.equal(server.confirmed.length, 2));
});

test("a report can be left out", async () => {
  await drop("noon_statement_detail.xlsx", "bank_statement.xlsx");
  await screen.findByRole("button", { name: "Save all 2" });
  await press("Look: Bank statement");
  await press("Cancel this upload");
  await screen.findByRole("heading", { name: "2 reports in these files" });
  row("Bank statement").getByText("Left out");
  screen.getByRole("button", { name: "Save this report" });
});
