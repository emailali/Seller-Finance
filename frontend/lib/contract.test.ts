import assert from "node:assert/strict";
import { test, vi } from "vitest";
import {
  checkExpense, checkExpenseList, checkFlags, checkInspection, checkMe, checkOverview, checkUpload, checkUploadList,
} from "./contract.ts";

const metric = (amount: unknown, more = {}) => ({ amount, lowest: amount, highest: amount, status: "matched", reasons: [], ...more });
const overview = (net: unknown) => ({
  currency: "AED", is_sample: false, marketplace: "all", period: { from: "2026-12-01", to: "2026-12-23" }, statements: 1,
  latest_statement_on: "2026-12-14", lines_without_vat_facts: 0, held_rows: 0,
  net_sales_ex_vat: net, marketplace_costs: metric("1.00"), contribution_after_marketplace_costs: metric("1.00"),
  expected_payout: metric("1.00"), points: [], points_are_months: false, payout_bridge: [],
});

test("accepts two-decimal strings and rejects everything else", () => {
  assert.ok(checkOverview(overview(metric("1250.50"))));
  for (const bad of [1250.5, "1250.505", "1E+3", "NaN"])
    assert.throws(() => checkOverview(overview(metric(bad))), /net_sales_ex_vat/, String(bad));
});

test("a range has no amount, and an exact figure no range", () => {
  const range = { lowest: "1035.24", highest: "1070.00" };
  assert.ok(checkOverview(overview(metric(null, range))));
  for (const bad of [metric("1050.00", range), metric("1035.24", range), metric(null, { lowest: "2.00", highest: "1.00" })])
    assert.throws(() => checkOverview(overview(bad)), /net_sales_ex_vat/);
  assert.throws(() => checkOverview(overview(metric(null))), /net_sales_ex_vat/);
});

test("codes of a newer server never make a figure look better", () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  const net = checkOverview(overview(metric("1.00", { status: "verified", reasons: ["held_rows", "moon_phase"] }))).net_sales_ex_vat;
  assert.deepEqual([net.status, net.reasons], ["incomplete", ["held_rows"]]);
  const flag = { kind: "moon_phase", check: null, status: "ok", count: 1, other_count: 0, amount: null, names: [], target: "https://x.example" };
  const [shown] = checkFlags([flag]);
  assert.deepEqual([shown.kind, shown.status, shown.target], ["unknown", "incomplete", null]);
  assert.equal(warn.mock.calls.length, 5);
  warn.mockRestore();
  assert.throws(() => checkFlags([{ ...flag, amount: 3.25 }]), /flags.amount/);
});

const entry = {
  id: "1", amount: "5.00", vat_amount: null, description: "", date: "2026-12-01", category: "Rent", note: "",
  treatment: "operating", currency: "AED", created_at: "", is_sample: false, reversal_of: null, is_scheduled: false, version: 1,
};

test("an amount without a currency, or with something that is none, never reaches the screen", () => {
  for (const bad of [undefined, null, "", "$", "Dirhams", "aed", 784]) {
    assert.throws(() => checkExpense({ ...entry, currency: bad }), /expense.currency/, String(bad));
    assert.throws(() => checkOverview({ ...overview(metric("1.00")), currency: bad }), /currency/, String(bad));
  }
  assert.equal(checkExpense({ ...entry, currency: "SAR" }).currency, "SAR");
});

test("an expense needs a known treatment", () => {
  assert.ok(checkExpense(entry));
  assert.throws(() => checkExpense({ ...entry, treatment: undefined }), /treatment/);
});

test("an expense needs a version, a scheduled flag and an exact or empty VAT amount", () => {
  assert.ok(checkExpense({ ...entry, vat_amount: "0.25" }));
  for (const bad of [0, 1.5, "1", null, undefined])
    assert.throws(() => checkExpense({ ...entry, version: bad }), /version/, String(bad));
  for (const bad of [0.25, "0.255", "", undefined])
    assert.throws(() => checkExpense({ ...entry, vat_amount: bad }), /vat_amount/, String(bad));
  assert.throws(() => checkExpense({ ...entry, is_scheduled: undefined }), /is_scheduled/);
});

test("the expense list needs its entries and all four totals", () => {
  const totals = {
    actual_operating_total: "1.00", actual_excluded_inventory_total: "0.00",
    upcoming_operating_total: "0.00", upcoming_excluded_inventory_total: "0.00",
  };
  assert.ok(checkExpenseList({ currency: "AED", expenses: [entry], totals }));
  assert.throws(() => checkExpenseList([entry]), /expense list/);
  assert.throws(() => checkExpenseList({ currency: "AED", expenses: [entry] }), /totals/);
  for (const name of Object.keys(totals))
    assert.throws(() => checkExpenseList({ currency: "AED", expenses: [], totals: { ...totals, [name]: 1 } }), new RegExp(name));
});

test("a session needs known roles and a CSRF token", () => {
  const me = {
    user: { id: "u" }, organizations: [{ id: "o", name: "Shop", role: "owner" }],
    active_organization_id: null, csrf_token: "t",
  };
  assert.ok(checkMe(me));
  assert.throws(() => checkMe({ ...me, csrf_token: undefined }), /csrf_token/);
  assert.throws(() => checkMe({ ...me, organizations: [{ id: "o", name: "Shop", role: "admin" }] }), /role/);
});

test("an upload needs a known state, whole sizes and an answer about its raw files", () => {
  const file = {
    id: "f", file_type: "csv", size_bytes: 27, sha256: "a".repeat(64), created_at: "", raw_expires_at: "",
    raw_deleted_at: null,
  };
  const upload = (changes: object) => ({
    id: "u", state: "uploaded", failure_code: null, report_type: null, created_at: "", files: [{ ...file, ...changes }],
  });
  assert.ok(checkUpload(upload({})));
  const wrong: [object, RegExp][] = [
    [{ raw_deleted_at: undefined }, /raw_deleted_at/], [{ raw_deleted_at: true }, /raw_deleted_at/],
    [{ size_bytes: "27" }, /size_bytes/], [{ size_bytes: 0 }, /size_bytes/], [{ sha256: "abc" }, /sha256/],
    [{ file_type: 1 }, /file_type/],
  ];
  for (const [changes, field] of wrong) assert.throws(() => checkUpload(upload(changes)), field);
  assert.throws(() => checkUpload({ ...upload({}), state: undefined }), /state/);
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  const newer = checkUpload({ ...upload({ file_type: "pdf" }), state: "done", report_type: "Fatima 050" });
  assert.deepEqual([newer.state, newer.report_type, newer.files[0].file_type], ["unknown", "unknown", "unknown"]);
  assert.equal(warn.mock.calls.length, 3);
  assert.ok(!warn.mock.calls.flat().some((line) => /Fatima/.test(line)), "only something like a code is logged");
  warn.mockRestore();

  const limits = { max_file_bytes: 1, max_files: 1, file_types: ["csv"] };
  assert.ok(checkUploadList({ uploads: [upload({})], limits }));
  const more = checkUploadList({ uploads: [], limits: { ...limits, file_types: ["csv", "pdf"] } });
  assert.deepEqual(more.limits.file_types, ["csv"], "it cannot send what it does not know");
  assert.throws(() => checkUploadList({ uploads: [], limits: { ...limits, max_file_bytes: null } }), /max_file_bytes/);
  assert.throws(() => checkUploadList({ uploads: [] }), /limits/);
});

test("an inspection never reads as fine when it does not say so", () => {
  const upload = { id: "u", state: "inspected", failure_code: null, report_type: null, created_at: "", files: [] };
  const sheet = {
    name: null, is_hidden: false, rows: 0, columns: 0, header_row: null, headers: [], formula_cells: 0,
  };
  const inspection = (file: object, part: object = {}) => ({
    upload,
    files: [{ file_id: "f", problem: null, encoding: null, delimiter: null, sheets: [{ ...sheet, ...part }], ...file }],
  });
  assert.ok(checkInspection(inspection({})));
  assert.ok(checkInspection(inspection({ problem: { code: "has_macros", detail: "x" } })));
  const wrong: [object, object, RegExp][] = [
    [{ problem: undefined }, {}, /problem/], [{ problem: { code: null, detail: "x" } }, {}, /code/],
    [{ encoding: undefined }, {}, /encoding/], [{}, { rows: -1 }, /rows/], [{}, { header_row: 0 }, /header_row/],
    [{}, { is_hidden: undefined }, /is_hidden/], [{}, { headers: [1] }, /headers/],
  ];
  for (const [file, part, field] of wrong) assert.throws(() => checkInspection(inspection(file, part)), field);
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  const [file] = checkInspection(inspection({ problem: { code: "new", detail: "Why" }, encoding: "latin" })).files;
  assert.deepEqual([file.problem, file.encoding], [{ code: "unknown", detail: "Why" }, null], "still a problem");
  warn.mockRestore();
});
