// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, test, vi } from "vitest";
import type { ReportQuery } from "@/lib/api";

const mocks = vi.hoisted(() => ({
  role: "owner", table: vi.fn<(kind: string, query: unknown) => Promise<Blob>>(), everything: vi.fn<() => Promise<Blob>>(),
  saved: [] as [Blob, string][],
}));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  exportsApi: { exportTable: mocks.table, exportEverything: mocks.everything },
}));
vi.mock("@/lib/download", () => ({ saveFile: (file: Blob, name: string) => mocks.saved.push([file, name]) }));
vi.mock("@/components/session/session-provider", () => ({ useSession: () => ({ organization: { role: mocks.role } }) }));

import { ApiError, createHttpApi } from "@/lib/api";
import { ExportMenu } from "./export-menu";
import { FiltersProvider } from "./filters-provider";

const file = new Blob(["a"], { type: "text/csv" });
beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  Element.prototype.scrollIntoView ??= () => {};
  Element.prototype.hasPointerCapture ??= () => false;
  mocks.role = "owner";
  mocks.saved.length = 0;
  mocks.table.mockReset().mockResolvedValue(file);
  mocks.everything.mockReset().mockResolvedValue(file);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function open() {
  const user = userEvent.setup();
  render(<FiltersProvider><ExportMenu /></FiltersProvider>);
  await user.click(screen.getByRole("button", { name: "Export" }));
  return user;
}

test("a file has the range and marketplace of the page, and says so in its name", async () => {
  const user = await open();
  await user.click(screen.getByRole("menuitem", { name: /^Statement lines/ }));
  await screen.findByText("Statement lines downloaded.");
  const [kind, query] = mocks.table.mock.calls[0] as [string, ReportQuery];
  assert.equal(kind, "statement-lines");
  assert.equal(query.marketplace, "all");
  assert.deepEqual(mocks.saved, [[file, `ledgerpulse-statement-lines-AED-${query.from}-to-${query.to}.csv`]]);
});

test("a refusal is shown in the server's words, and nothing is saved", async () => {
  mocks.table.mockRejectedValue(new ApiError("Too many downloads in the last hour. Please try again later.", 429));
  const user = await open();
  await user.click(screen.getByRole("menuitem", { name: /^Orders/ }));
  assert.match((await screen.findByRole("alert")).textContent ?? "", /Too many downloads/);
  assert.equal(mocks.saved.length, 0);
});

test("only an owner is offered all records", async () => {
  const user = await open();
  await user.click(screen.getByRole("menuitem", { name: /^All records/ }));
  await screen.findByText("All records downloaded.");
  assert.equal(mocks.saved[0][1], "ledgerpulse-all-records.zip");
  cleanup();
  mocks.role = "accountant";
  await open();
  assert.equal(screen.queryByRole("menuitem", { name: /^All records/ }), null);
  assert.ok(screen.getByRole("menuitem", { name: /^Expenses/ }));
});

test("an answer that is not a file is never saved as one", async () => {
  vi.stubGlobal("fetch", async () => new Response("<html>", { headers: { "Content-Type": "text/html" } }));
  const client = createHttpApi("https://api.example.com");
  await assert.rejects(client.exportEverything(), /did not send a file/);
});
