import assert from "node:assert/strict";
import { beforeAll, test } from "vitest";
import { checkExpense, checkExpenseList } from "@/lib/contract";
import { addDays, todayInUae } from "@/lib/period";
import { EXPENSE_CATEGORIES, type Expense, type ExpenseInput } from "@/lib/types";
import { API_URL, Browser, checkError, input, join, newKey, newOwner } from "./browser";

const EXPENSE = [
  "amount", "category", "created_at", "currency", "date", "description", "id", "is_sample", "is_scheduled", "note",
  "reversal_of", "treatment", "vat_amount", "version",
];
const MONEY = /^-?(0|[1-9]\d*)\.\d{2}$/;
const today = todayInUae();
const UNKNOWN = "00000000-0000-4000-8000-000000000000";

/** Checks the body on the wire, because the client hands over what it parsed. */
function checkWire(value: unknown): Expense {
  const entry = checkExpense(value);
  assert.deepEqual(Object.keys(entry).sort(), EXPENSE);
  assert.match(entry.amount, MONEY);
  if (entry.vat_amount !== null) assert.match(entry.vat_amount, MONEY);
  assert.equal(entry.is_sample, false);
  assert.match(entry.created_at, /^\d{4}-\d\d-\d\dT[\d:.]+Z$/);
  return entry;
}
async function create(person: Browser, fields: Partial<ExpenseInput> = {}): Promise<Expense> {
  const entry = await person.run((api) => api.createExpense(input(fields), newKey()));
  assert.equal(person.last.status, 201);
  return checkWire(entry);
}
async function list(person: Browser, period?: { from: string; to: string }) {
  await person.run((api) => api.listExpenses(period));
  const body = checkExpenseList(person.last.json);
  assert.deepEqual(Object.keys(body).sort(), ["currency", "expenses", "totals"]);
  body.expenses.forEach(checkWire);
  for (const total of Object.values(body.totals)) assert.match(total, MONEY);
  return body;
}

let owner: Browser;
beforeAll(async () => {
  owner = await newOwner();
});

test("an empty list still has four totals", async () => {
  assert.deepEqual(await list(owner), {
    currency: "AED",
    expenses: [],
    totals: {
      actual_operating_total: "0.00", actual_excluded_inventory_total: "0.00",
      upcoming_operating_total: "0.00", upcoming_excluded_inventory_total: "0.00",
    },
  });
});

test("the list, its totals and the period filter", async () => {
  const person = await newOwner();
  await create(person, { amount: "0.10", date: "2026-01-15" });
  await create(person, { amount: "0.20", date: "2026-02-15" });
  await create(person, { amount: "1000", date: "2026-01-31", treatment: "excluded_inventory" });
  const cheque = await create(person, { amount: "8500.5", date: addDays(today, 40) });
  await create(person, { amount: "70.00", date: addDays(today, 40), treatment: "excluded_inventory" });
  assert.deepEqual([cheque.is_scheduled, cheque.amount], [true, "8500.50"]);

  const upcoming = { upcoming_operating_total: "8500.50", upcoming_excluded_inventory_total: "70.00" };
  const all = await list(person);
  assert.deepEqual(all.totals, { actual_operating_total: "0.30", actual_excluded_inventory_total: "1000.00", ...upcoming });
  assert.deepEqual(all.expenses.map((e) => e.is_scheduled), [true, true, false, false, false]);

  const january = await list(person, { from: "2026-01-01", to: "2026-01-31" });
  assert.deepEqual(january.totals, { actual_operating_total: "0.10", actual_excluded_inventory_total: "1000.00", ...upcoming });
  assert.deepEqual(january.expenses, all.expenses, "a period narrows the totals only");
  await person.refused(422, /must not be after/, (api) => api.listExpenses({ from: "2026-02-01", to: "2026-01-01" }));
  await person.refused(422, /^From must be a date/, (api) => api.listExpenses({ from: "", to: "2026-01-01" }));
});

test("amounts keep every digit", async () => {
  const person = await newOwner();
  for (const [sent, vat, received, receivedVat] of [
    ["999999999999.99", "0.01", "999999999999.99", "0.01"], ["0.05", "0", "0.05", "0.00"], ["7", null, "7.00", null],
  ] as const) {
    const entry = await create(person, { amount: sent, vat_amount: vat });
    assert.deepEqual([entry.amount, entry.vat_amount], [received, receivedVat]);
    // As text, so that a JSON number cannot hide behind JSON.parse.
    assert.ok(person.last.text.includes(`"amount":"${received}"`));
  }
  await create(person, { amount: "999999999999.99" });
  assert.equal((await list(person)).totals.actual_operating_total, "2000000000007.03");
});

test("every category and treatment is known on both sides", async () => {
  for (const category of EXPENSE_CATEGORIES) assert.equal((await create(owner, { category })).category, category);
  const response = await fetch(`${API_URL}/openapi.json`);
  const { Expense: schema } = (await response.json()).components.schemas;
  assert.deepEqual(schema.properties.category.enum, [...EXPENSE_CATEGORIES]);
  assert.deepEqual(schema.properties.treatment.enum, ["operating", "excluded_inventory"]);
});

test("a retry with the same key returns the same entry", async () => {
  const key = newKey();
  const first = await owner.run((api) => api.createExpense(input({ vat_amount: "5.00" }), key));
  const again = await owner.run((api) => api.createExpense(input({ vat_amount: "5.00" }), key));
  assert.equal(owner.last.status, 200);
  assert.deepEqual(checkWire(owner.last.json), first);
  assert.deepEqual(again, first);
  await owner.refused(409, /already saved with different details/, (api) =>
    api.createExpense(input({ vat_amount: "5.01" }), key));
});

test("an edit raises the version, and a stale one is refused", async () => {
  const entry = await create(owner, { vat_amount: "5.00" });
  const edited = await owner.run((api) => api.updateExpense(entry.id, input({ vat_amount: null, note: "x" }), 1));
  assert.deepEqual(checkWire(owner.last.json), { ...entry, vat_amount: null, note: "x", version: 2 });
  await owner.refused(409, /Someone else changed/, (api) => api.updateExpense(entry.id, input({}), 1));
  assert.equal(edited.version, 2);
});

test("delete, restore and reverse", async () => {
  const entry = await create(owner, { vat_amount: "5.00" });
  await owner.run((api) => api.deleteExpense(entry.id));
  assert.deepEqual([owner.last.status, owner.last.text], [204, ""]);
  await owner.run((api) => api.restoreExpense(entry.id));
  assert.deepEqual([owner.last.status, checkWire(owner.last.json)], [200, { ...entry, version: 3 }]);

  const key = newKey();
  const reversal = await owner.run((api) => api.reverseExpense(entry.id, today, key));
  assert.equal(owner.last.status, 201);
  checkWire(owner.last.json);
  assert.deepEqual(
    [reversal.amount, reversal.vat_amount, reversal.reversal_of, reversal.date],
    ["-105.00", "-5.00", entry.id, today],
  );
  assert.deepEqual(await owner.run((api) => api.reverseExpense(entry.id, today, key)), reversal);
  assert.equal(owner.last.status, 200);

  await owner.refused(409, /already been reversed/, (api) => api.reverseExpense(entry.id, today, newKey()));
  await owner.refused(409, /Delete the reversal first/, (api) => api.deleteExpense(entry.id));
  await owner.refused(409, /cannot be edited/, (api) => api.updateExpense(reversal.id, input({}), 1));
  await owner.run((api) => api.deleteExpense(reversal.id));
  await owner.run((api) => api.deleteExpense(entry.id));
  await owner.refused(409, /Restore that entry first/, (api) => api.restoreExpense(reversal.id));
});

test("the reversal of a scheduled entry keeps its date", async () => {
  const date = addDays(today, 40);
  const cheque = await create(owner, { date });
  const reversal = await owner.run((api) => api.reverseExpense(cheque.id, today, newKey()));
  assert.deepEqual([reversal.date, reversal.is_scheduled], [date, true]);
});

test("invalid entries get one readable sentence", async () => {
  const body = input({});
  const cases: [object | string, RegExp][] = [
    [{ ...body, amount: 105 }, /^Amount must be .*written as text/],
    [{ ...body, amount: "10.005" }, /two decimal places/],
    [{ ...body, amount: "1E+3" }, /^Amount/],
    [{ ...body, vat_amount: "105.01" }, /VAT amount must not be more than the amount/],
    [{ ...body, treatment: undefined }, /^Treatment is required/],
    [{ ...body, category: "Stock" }, /^Category must be one of/],
    [{ ...body, date: "15/01/2026" }, /^Date must be a date/],
    [{}, /\. .* more to fix\.$/],
    ["{", /not valid JSON/],
  ];
  for (const [sent, reason] of cases)
    checkError(await owner.raw("POST", "/v1/expenses", sent, { "Idempotency-Key": newKey() }), 422, reason);
  checkError(await owner.raw("POST", "/v1/expenses", body), 422, /Idempotency-Key is required/i);
  checkError(await owner.raw("DELETE", "/v1/expenses/not-an-id"), 422, /not a valid id/);
});

test("a viewer reads the same list and changes nothing", async () => {
  const entry = await create(owner);
  const viewer = await join(owner, "viewer");
  assert.deepEqual(await list(viewer), await list(owner));
  const changes: ((api: Browser["api"]) => Promise<unknown>)[] = [
    (api) => api.createExpense(input({}), newKey()),
    (api) => api.updateExpense(entry.id, input({}), 1),
    (api) => api.deleteExpense(entry.id),
    (api) => api.restoreExpense(entry.id),
    (api) => api.reverseExpense(entry.id, today, newKey()),
  ];
  for (const change of changes) await viewer.refused(403, /can view this but not change it/, change);
});

test("another organization's entry looks exactly like one that does not exist", async () => {
  const entry = await create(owner);
  const stranger = await newOwner();
  assert.deepEqual((await list(stranger)).expenses, []);
  const calls: ((id: string) => (api: Browser["api"]) => Promise<unknown>)[] = [
    (id) => (api) => api.updateExpense(id, input({}), 1),
    (id) => (api) => api.deleteExpense(id),
    (id) => (api) => api.restoreExpense(id),
    (id) => (api) => api.reverseExpense(id, today, newKey()),
  ];
  for (const call of calls) {
    const theirs = await stranger.refused(404, /not found/, call(entry.id));
    const unknown = await stranger.refused(404, /not found/, call(UNKNOWN));
    assert.equal(theirs.text, unknown.text);
  }
});

test("an organization without reports has no figure and no flag", async () => {
  const query = { from: today, to: today, marketplace: "all" as const };
  const overview = await owner.run((api) => api.getOverview(query));
  assert.deepEqual([overview?.statements, overview?.latest_statement_on, overview?.points], [0, null, []]);
  assert.deepEqual(overview?.expected_payout.reasons, ["no_statement"]);
  assert.deepEqual(await owner.run((api) => api.listAdvisorFlags(query)), []);
});

test("an unexpected failure gives a reference and no detail of the cause", async () => {
  await fetch(`${API_URL}/test/break`);
  try {
    const failure = await owner.refused(500, /reference/i, (api) => api.listExpenses());
    assert.match(failure.text, /[0-9a-f]{8}/);
    assert.doesNotMatch(failure.text, /permission|denied|live_expenses|psycopg|Traceback/i);
    assert.equal(failure.headers.get("access-control-allow-origin"), "http://localhost:3000");
  } finally {
    await fetch(`${API_URL}/test/repair`);
  }
  await list(owner);
});

/** Has no caller in the frontend yet, so `contract.ts` has nothing to check. Move a line out when it gets one. */
const NOT_IN_THE_FRONTEND = [
  "GET /health", "GET /ready", "GET /health/cleanup", "POST /v1/auth/logout-everywhere",
];
test("no endpoint was added without a decision about its contract test", async () => {
  const { paths } = await (await fetch(`${API_URL}/openapi.json`)).json();
  const described = Object.entries(paths as Record<string, object>).flatMap(([path, methods]) =>
    Object.keys(methods).map((method) => `${method.toUpperCase()} ${path.replace(/\{\w+\}/g, "{id}")}`));
  const known = [
    ...NOT_IN_THE_FRONTEND,
    "POST /v1/auth/login", "GET /v1/auth/me", "POST /v1/auth/logout", "PUT /v1/auth/organization",
    "GET /v1/analytics", "GET /v1/analytics/orders", "GET /v1/analytics/orders/{id}/{id}", "GET /v1/overview", "GET /v1/advisor/flags", "GET /v1/expenses", "POST /v1/expenses", "PUT /v1/expenses/{id}", "DELETE /v1/expenses/{id}",
    "POST /v1/expenses/{id}/restore", "POST /v1/expenses/{id}/reverse",
    "GET /v1/uploads", "POST /v1/uploads", "GET /v1/uploads/{id}", "POST /v1/uploads/{id}/files",
    "POST /v1/uploads/{id}/inspect", "POST /v1/uploads/{id}/cancel",
    "POST /v1/uploads/{id}/identify", "POST /v1/uploads/{id}/map", "POST /v1/uploads/{id}/validate", "POST /v1/uploads/{id}/preview",
    "POST /v1/uploads/{id}/confirm", "PUT /v1/uploads/{id}/currency", "POST /v1/uploads/{id}/reset", "GET /v1/saved-history", "POST /v1/saved-history/clear", "GET /v1/currencies", "GET /v1/uploads/{id}/result", "GET /v1/marketplace-accounts",
    "GET /v1/uploads/{id}/held-rows", "POST /v1/uploads/{id}/held-rows/decide", "POST /v1/uploads/{id}/held-rows/reopen",
    "POST /v1/marketplace-accounts",
    "POST /v1/leads", "GET /v1/payouts", "POST /v1/payouts/confirm", "POST /v1/payouts/take-back", "GET /v1/reconciliation", "GET /v1/fees",
    "GET /v1/products", "POST /v1/products/costs", "POST /v1/products/costs/{id}/take-back", "POST /v1/products/join",
    "GET /v1/exports/{id}", "GET /v1/exports/everything", "POST /v1/issues",
    "GET /v1/members", "POST /v1/members", "DELETE /v1/members/{id}", "POST /v1/members/{id}/invitation", "POST /v1/auth/organization", "PUT /v1/organization", "POST /v1/auth/password-link", "POST /v1/auth/password",
  ];
  assert.deepEqual(described.sort(), known.sort());
});
