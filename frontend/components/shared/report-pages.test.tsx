// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MotionGlobalConfig } from "framer-motion";
import { afterEach, beforeEach, test, vi } from "vitest";
import type { FinanceApi, ReportQuery } from "@/lib/api";
import type { FeesPage, Payout, PayoutPage, Product, ProductPage, Reconciliation } from "@/lib/types";

const mocks = vi.hoisted(() => ({ api: {} as Record<string, unknown>, role: "owner" }));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  // The pages keep the function that they first saw, as in the app
  api: new Proxy({}, { get: (_, name: string) => (...args: unknown[]) => (mocks.api[name] as (...all: unknown[]) => unknown)(...args) }),
}));
vi.mock("@/components/session/session-provider", () => ({ useSession: () => ({ organization: { role: mocks.role } }) }));

import { CurrencyChoice } from "@/components/layout/currency-choice";
import { FiltersProvider } from "@/components/layout/filters-provider";
import { Fees } from "@/components/fees/fees";
import { MonthCheck } from "@/components/payouts/month-check";
import { Payouts } from "@/components/payouts/payouts";
import { Products } from "@/components/products/products";
import { ApiError } from "@/lib/api";
import { checkFees, checkPayout, checkPayouts, checkProducts, checkReconciliation } from "@/lib/contract-reports";

const payout = (more: Partial<Payout> = {}): Payout => ({
  account_id: "a-1", account: "Main shop", marketplace: "amazon_ae", payout_ref: "S-1", origin: "statement", upload_id: "u-1",
  period_start: "2026-12-01", ended_on: "2026-12-14", paid_on: "2026-12-16", net_payout: "82.50", stated: "82.50", listed: null,
  expected: "82.50", expected_from: "statement", report_check: "passed", report_difference: "0.00", held_rows: 0, held_amount: "0.00",
  reserve_held: "0.00", reserve_released: "0.00", state: "waiting", confirmation: null, taken_back: [], ...more,
});
const totals = (more: Partial<PayoutPage["totals"]> = {}): PayoutPage["totals"] => ({
  expected: "82.50", payouts: 1, confirmed: 0, received: null, difference: null, waiting: 1, waiting_amount: "82.50", listed_only: 0,
  listed_only_amount: "0.00", reserve_held: "0.00", reserve_released: "0.00", ...more,
});
const about = ({ from, to, marketplace }: ReportQuery) => ({ currency: "AED", period: { from, to }, marketplace, latest_statement_on: "2026-12-14" });
const payouts = (query: ReportQuery, rows: Payout[], sums = totals()): PayoutPage =>
  ({ ...about(query), totals: sums, payouts: rows, planned: [], planned_total: 0 });

const exact = (value: string) => ({ lowest: value, highest: value, amount: value });
const product = (more: Partial<Product> = {}): Product => ({
  id: null, listings: [{ account_id: "a-1", account: "Main shop", marketplace: "amazon_ae", sku: "CUP" }], sold_items: 3, units: 4,
  items_without_quantity: 0, items_without_cost: 3, items_counted_earlier: 0, net_sales: exact("310.00"),
  contribution: { lowest: "277.86", highest: "298.09", amount: null }, product_costs: "0.00", contribution_after_product_costs: null,
  cost_state: "no_cost", costs: [], same_code_as: null, ...more,
});
const products = (query: ReportQuery, rows: Product[], more: Partial<ProductPage> = {}): ProductPage => ({
  ...about(query), statements: 1, products: rows, products_total: rows.length, can_change: true,
  totals: {
    products_sold: 1, contribution: { lowest: "247.86", highest: "269.52", amount: null }, not_by_product: exact("-30.00"),
    product_costs: "0.00", contribution_after_product_costs: null, items_without_product: 0, items_without_cost: 3,
    items_without_quantity: 0, items_counted_earlier: 0, products_without_cost: 1,
  }, ...more,
});
const fees = (query: ReportQuery, more: Partial<FeesPage> = {}): FeesPage => ({
  ...about(query), status: "matched", statements: 1, held_rows: 0, gross_sales: "1500.00", fees: "240.00", fees_percent: "16.0",
  charged: "260.00", given_back: "20.00", vat_on_fees: "2.50", refunds: "200.00", refunds_percent: "13.3",
  groups: [{ key: "commission", amount: "180.00", percent_of_sales: "12.0" }],
  names: [
    { group: "commission", marketplace: "amazon_ae", name: "Commission", is_by_hand: false, lines: 2, charged: "150.00", given_back: "20.00", amount: "130.00" },
    { group: "other_fees", marketplace: "noon", name: null, is_by_hand: true, lines: 1, charged: "5.00", given_back: "0.00", amount: "5.00" },
  ],
  points: [{ from: "2026-12-14", to: "2026-12-14", groups: { commission: "180.00", fulfilment: "60.00" }, refunds: "200.00", percent_of_sales: "16.0" }],
  points_are_months: false,
  refunded_products: [{ marketplace: null, account: null, sku: null, items: 0, sold: "0.00", refunded: "20.00", fees_given_back: "0.00", percent_of_sales: null }],
  refunded_products_total: 1,
  unusual: [{ account_id: "a-1", marketplace: "amazon_ae", account: "Main shop", order_ref: "404-5", sku: "CUP", sold: "200.00", charged: "28.00", percent: "14.0", usual_percent: "15.0", compared_items: 5, difference: "-2.00" }],
  unusual_total: 1, unusual_above: "0.00", compared_items: 5, ...more,
});

beforeEach(() => {
  MotionGlobalConfig.skipAnimations = true;
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  Element.prototype.scrollIntoView ??= () => {};
  mocks.role = "owner";
  mocks.api = { getCurrencies: async () => ({ current: "AED", saved: [] }) };
});
afterEach(cleanup);
const use = (more: Partial<FinanceApi>) => Object.assign(mocks.api, more);
const show = (page: React.ReactNode) => render(<FiltersProvider>{page}</FiltersProvider>);
const stat = (name: string) => within(screen.getByRole("region", { name }));

test("nothing confirmed is said in words, never as a zero", async () => {
  use({ getPayouts: async (query) => checkPayouts(payouts(query, [payout()])) });
  show(<Payouts />);
  await screen.findByText("Nothing confirmed yet");
  assert.ok(stat("Difference").getByText("Nothing to compare yet"));
  assert.ok(stat("Still to confirm").getByText("1 payout waiting"));
});

test("confirming sends what was typed, with the amount that was seen", async () => {
  const sent: unknown[] = [];
  let said: Payout = payout();
  use({
    getPayouts: async (query) => checkPayouts(payouts(query, [said])),
    confirmPayout: async (row, amount, day) => {
      sent.push([row.payout_ref, row.expected, amount, day]);
      said = payout({ state: "differs", confirmation: { bank_amount: amount, received_on: day, confirmed_at: "2026-12-20T10:00:00Z", difference: "-2.50" } });
      return checkPayout(said);
    },
  });
  show(<Payouts />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Confirm S-1 at the bank" }));
  const dialog = within(screen.getByRole("dialog"));
  await user.click(dialog.getByRole("button", { name: "Save" }));
  assert.ok(dialog.getByText("Enter an amount."));
  assert.deepEqual(sent, []);
  await user.type(dialog.getByLabelText("Amount received (AED)"), "80");
  assert.ok(dialog.getByText("Differs"));
  await user.click(dialog.getByRole("button", { name: "Save" }));
  await screen.findByText("S-1 is saved with a difference. No other figure changed.");
  assert.deepEqual(sent, [["S-1", "82.50", "80.00", "2026-12-16"]]);
  await screen.findByRole("button", { name: "Take back the confirmation of S-1" });
});

test("a refused confirmation keeps the dialog and what was typed", async () => {
  let asked = 0;
  use({
    getPayouts: async (query) => { asked += 1; return checkPayouts(payouts(query, [payout()])); },
    confirmPayout: async () => { throw new ApiError("The amount of this payout changed.", 409); },
  });
  show(<Payouts />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Confirm S-1 at the bank" }));
  await user.type(screen.getByLabelText("Amount received (AED)"), "82.50");
  await user.click(screen.getByRole("button", { name: "Save" }));
  assert.equal((await screen.findByRole("alert")).textContent, "The amount of this payout changed.");
  assert.equal((screen.getByLabelText("Amount received (AED)") as HTMLInputElement).value, "82.50");
  await waitFor(() => assert.equal(asked, 2));
});

test("a viewer cannot confirm, and what only stands on Noon's list is told apart", async () => {
  mocks.role = "viewer";
  const listed = payout({ origin: "list", net_payout: null, stated: null, listed: "82.50", expected_from: "list", report_check: "not_possible", report_difference: null });
  use({ getPayouts: async (query) => checkPayouts(payouts(query, [listed], totals({ expected: "0.00", payouts: 0, waiting: 0, waiting_amount: "0.00", listed_only: 1, listed_only_amount: "82.50" }))) });
  show(<Payouts />);
  assert.ok((await screen.findAllByText("No statement saved")).length > 0);
  assert.equal(screen.queryByRole("button", { name: /Confirm/ }), null);
});

test("fees show a rate below the usual one without a minus sign", async () => {
  use({ getFees: async (query) => checkFees(fees(query)) });
  show(<Fees />);
  const table = within(await screen.findByRole("region", { name: "Table of unusual commissions" }));
  assert.ok(table.getByText("below usual"));
  assert.ok(table.getByText("2.00"));
  assert.ok(screen.getByText("Decided by hand"));
  assert.ok(screen.getByText("Product not named"));
  assert.ok(stat("Marketplace fees").getByText("16.0% of gross sales"));
});

test("nothing to compare is not shown as an amount of zero", async () => {
  use({ getFees: async (query) => checkFees(fees(query, { unusual: [], unusual_total: 0, compared_items: 0 })) });
  show(<Fees />);
  await screen.findByText("Needs three sales of one product");
});

test("a missing cost is said, and entering one sends it", async () => {
  const sent: unknown[] = [];
  let row = product();
  use({
    getProducts: async (query) => checkProducts(products(query, [row])),
    saveCost: async (code, cost, from, replaces) => {
      sent.push([code.account_id, code.sku, cost, replaces]);
      const saved = { id: "c-1", unit_cost: cost, effective_from: from };
      row = product({ id: "p-1", costs: [saved], cost_state: "known", items_without_cost: 0, product_costs: "160.00", contribution_after_product_costs: { lowest: "117.86", highest: "138.09", amount: null } });
      return saved;
    },
  });
  show(<Products />);
  await screen.findByText("No cost");
  assert.ok(stat("Contribution after product costs").getByText("3 sold items without a cost"));
  assert.doesNotMatch(document.body.textContent ?? "", /net profit/i);
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Enter a cost of CUP" }));
  await user.type(screen.getByLabelText("Unit cost (AED)"), "40");
  await user.click(screen.getByRole("button", { name: "Save cost" }));
  await screen.findByText("The cost is saved.");
  assert.deepEqual(sent, [["a-1", "CUP", "40.00", null]]);
  await screen.findByRole("button", { name: /Take back the cost from/ });
  await user.type(screen.getByLabelText("Unit cost (AED)"), "41");
  await user.click(screen.getByRole("button", { name: "Save cost" }));
  await waitFor(() => assert.deepEqual(sent[1], ["a-1", "CUP", "41.00", "c-1"]));
});

test("the same code in another shop is only suggested", async () => {
  const other = { account_id: "a-2", account: "Noon shop", marketplace: "noon" as const, sku: "CUP" };
  const joined: unknown[] = [];
  use({
    getProducts: async (query) => checkProducts(products(query, [product({ same_code_as: other }), product({ listings: [other] })])),
    joinCodes: async (code, to) => { joined.push([code.account_id, to?.account_id]); },
  });
  show(<Products />);
  const user = userEvent.setup();
  await screen.findByText(/Same code in Noon/);
  assert.deepEqual(joined, []);
  await user.click(screen.getAllByRole("button", { name: "Enter a cost of CUP" })[0]);
  await user.click(screen.getByRole("button", { name: "Join" }));
  await waitFor(() => assert.deepEqual(joined, [["a-2", "a-1"]]));
});

test("a viewer sees costs and cannot change them", async () => {
  const row = product({ costs: [{ id: "c-1", unit_cost: "40.00", effective_from: "2026-12-01" }], cost_state: "known", items_without_cost: 0 });
  use({ getProducts: async (query) => checkProducts(products(query, [row], { can_change: false })) });
  show(<Products />);
  await userEvent.click(await screen.findByRole("button", { name: "Cost history of CUP" }));
  assert.ok(screen.getByText("Costs in use"));
  assert.equal(screen.queryByRole("button", { name: "Save cost" }), null);
  assert.equal(screen.queryByRole("button", { name: /Take back/ }), null);
});

test("a failure shows no figure, and an empty range leads to the latest statement", async () => {
  use({ getFees: async () => { throw new Error("No answer."); } });
  show(<Fees />);
  assert.match((await screen.findByRole("alert")).textContent ?? "", /could not be loaded/);
  cleanup();
  use({ getFees: async (query) => checkFees(fees(query, { statements: 0 })) });
  show(<Fees />);
  await screen.findByText("No statement ended in this range");
  cleanup();
  use({ getFees: async () => null });
  show(<Fees />);
  await screen.findByText("This page needs saved statements");
});

const QUERY: ReportQuery = { from: "2026-12-01", to: "2026-12-31", marketplace: "all" };
test("the checks refuse amounts that are not exact, and a result with costs missing", () => {
  assert.throws(() => checkPayout({ ...payout(), expected: 82.5 }));
  assert.throws(() => checkPayout({ ...payout(), stated: "82.505" }));
  assert.throws(() => checkFees({ ...fees(QUERY), fees: 240 }));
  assert.throws(() => checkFees({ ...fees(QUERY), fees_percent: 16 }));
  assert.throws(() => checkProducts(products(QUERY, [product({ contribution_after_product_costs: exact("1.00") })])));
  assert.throws(() => checkProducts(products(QUERY, [product({ listings: [] })])));
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  assert.equal(checkPayout({ ...payout(), state: "on_the_moon" }).state, "unknown");
  warn.mockRestore();
});

const month = ({ from, to, marketplace }: ReportQuery, more: Partial<Reconciliation> = {}): Reconciliation => ({
  currency: "AED", period: { from, to }, marketplace, state: "incomplete", problems: 0,
  statements: [{
    account_id: "a-1", account: "Main shop", statement_ref: "STMT-1", ended_on: "2026-12-04", is_saved: true, read: "85.00", stated: null,
    difference: null, held_rows: 0, charged: "15.00", invoiced: null, invoice_difference: null, payout: "cannot_check", invoices: "cannot_check",
  }],
  payouts: [], arrived: 0, arrived_amount: "0.00", not_due: 0, not_due_amount: "0.00", bank_until: null, balances: [], orders: null, stock: null, ...more,
});

test("a check without its report never reads as a pass", async () => {
  use({ getReconciliation: async (query) => checkReconciliation(month(query)) });
  show(<MonthCheck />);
  await screen.findByText("Some checks need a report");
  // The first check is in the table twice: in its column, and under the number on a phone
  assert.equal(screen.getAllByText("Cannot be checked").length, 5);
  assert.equal(screen.queryByText("Matches"), null);
});

test("the month check says what does not match, and what is not due yet", async () => {
  const row = { account_id: "a-1", account: "Main shop", bank_ref: null, received: null, received_on: null, by_amount: false };
  use({ getReconciliation: async (query) => checkReconciliation(month(query, {
    state: "differs", problems: 2, bank_until: "2026-12-30", not_due: 1, not_due_amount: "45.00",
    payouts: [
      { ...row, statement_ref: "STMT-1", amount: "85.00", day: "2026-12-05", is_sent: true, state: "missing" },
      { ...row, statement_ref: "STMT-2", amount: "45.00", day: "2027-01-03", is_sent: false, state: "not_due" },
    ],
    orders: {
      delivered: 3, on_statements: 2, not_yet: 0, missing: 1, outcome: "differs",
      items: [{ account: "Main shop", order_ref: "NA7", item_ref: "NA7-1", delivered_on: "2026-12-03" }],
    },
  })) });
  show(<MonthCheck />);
  await screen.findByText("Something does not match");
  screen.getByText("Not at the bank");
  screen.getByText("Not due yet");
  screen.getByText("NA7-1");
});

test("the month check stays away without any report", async () => {
  const asked = vi.fn(async (query: ReportQuery) => checkReconciliation(month(query, { state: "empty", statements: [] })));
  use({ getReconciliation: asked });
  show(<MonthCheck />);
  await waitFor(() => assert.ok(asked.mock.calls.length > 0));
  assert.equal(screen.queryByText("Month check"), null);
});

test("choosing a currency turns every page to it, and asks the server for nothing else", async () => {
  const asked: string[] = [];
  const saved = [{ currency: "AED", reports: 2, expenses: 1 }, { currency: "USD", reports: 1, expenses: 0 }];
  use({
    getCurrencies: async () => ({ current: "AED", saved }),
    getPayouts: async (query) => {
      asked.push(`payouts ${query.currency}`);
      return checkPayouts({ ...payouts(query, [payout()]), currency: query.currency ?? "AED" });
    },
    getReconciliation: async (query) => {
      asked.push(`check ${query.currency}`);
      return checkReconciliation({ ...month(query), currency: query.currency ?? "AED" });
    },
  });
  show(<><CurrencyChoice /><MonthCheck /><Payouts /></>);
  await screen.findByText(/compared with each other, in AED/);
  await userEvent.click(screen.getByRole("radio", { name: "USD" }));
  await screen.findByText(/compared with each other, in USD/);
  await screen.findByText(/all marketplaces, in USD/);
  assert.deepEqual(asked.toSorted(), ["check USD", "check undefined", "payouts USD", "payouts undefined"]);
  const amounts = [...document.querySelectorAll("data")].map((item) => item.textContent!);
  assert.ok(amounts.some((text) => text.startsWith("USD")));
  assert.ok(!amounts.some((text) => text.startsWith("AED")), "no amount keeps the old label");
});
