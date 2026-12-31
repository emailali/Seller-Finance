// @vitest-environment jsdom
import assert from "node:assert/strict";
import { beforeEach, test } from "vitest";
import { mockApi } from "./mock-api";
import { addDays, todayInUae } from "./period";

const KEY = "seller-finance.expenses.v1";
const today = todayInUae();
/** As saved in the browser before entries had a version or VAT. */
const old = (id: string, amount: string, date: string, treatment = "operating") => ({
  id, amount, description: "Rent", date, category: "Rent", note: "", treatment,
  created_at: "2026-12-01T00:00:00Z", is_sample: false, reversal_of: null,
});
const store = (...entries: unknown[]) => window.localStorage.setItem(KEY, JSON.stringify(entries));

beforeEach(() => window.localStorage.clear());

test("entries saved before this version are kept", async () => {
  store(old("a", "10.00", today));
  const { expenses } = await mockApi.listExpenses();
  assert.deepEqual(expenses, [{ ...old("a", "10.00", today), vat_amount: null, version: 1, currency: "AED", is_scheduled: false }]);
  assert.equal(window.localStorage.getItem(`${KEY}.unreadable`), null);
});

test("sample totals follow the same rule as the server", async () => {
  store(
    old("a", "1.00", addDays(today, -40)), old("b", "2.00", today), old("c", "4.00", today, "excluded_inventory"),
    old("d", "8.00", addDays(today, 5)), old("e", "16.00", addDays(today, 5), "excluded_inventory"),
  );
  const upcoming = { upcoming_operating_total: "8.00", upcoming_excluded_inventory_total: "16.00" };
  assert.deepEqual((await mockApi.listExpenses()).totals,
    { actual_operating_total: "3.00", actual_excluded_inventory_total: "4.00", ...upcoming });
  assert.deepEqual((await mockApi.listExpenses({ from: today, to: addDays(today, 30) })).totals,
    { actual_operating_total: "2.00", actual_excluded_inventory_total: "4.00", ...upcoming });
});

test("a stale edit is refused, and a reversal negates the VAT", async () => {
  store({ ...old("a", "105.00", today), vat_amount: "5.00" });
  const [entry] = (await mockApi.listExpenses()).expenses;
  const changed = await mockApi.updateExpense("a", { ...entry, note: "x" }, 1);
  assert.equal(changed.version, 2);
  await assert.rejects(mockApi.updateExpense("a", entry, 1), /changed/);
  assert.equal((await mockApi.reverseExpense("a", today, "key")).vat_amount, "-5.00");
});
