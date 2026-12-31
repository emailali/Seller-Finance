// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MotionGlobalConfig } from "framer-motion";
import { afterEach, beforeEach, test, vi } from "vitest";
import type { OrdersQuery, ReportQuery } from "@/lib/api";
import type { Analytics as Data, AnalyticsPoint, AnalyticsStatement } from "@/lib/types";

const mocks = vi.hoisted(() => ({ answer: null as unknown as (query: unknown) => Promise<unknown>, orders: null as unknown as (query: unknown) => Promise<unknown> }));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  api: { getCurrencies: async () => ({ current: "AED", saved: [{ currency: "AED", reports: 1, expenses: 0 }] }), getAnalytics: (query: unknown) => mocks.answer(query), listOrders: (query: unknown) => mocks.orders(query) },
}));

import { FiltersProvider, useFilters } from "@/components/layout/filters-provider";
import { pointsOf, warnings } from "@/lib/analytics";
import { checkAnalytics, checkOrders } from "@/lib/contract";
import { Analytics } from "./analytics";

const point = (day: string, more: Partial<AnalyticsPoint> = {}): AnalyticsPoint => ({
  from: day, to: day, statements: 1, gross_sales: "100.00", net_payout: "82.50", held_amount: "0.00", held_rows: 0,
  converted_rows: 4, fee_drag_percent: "15.0", held_percent: "0.0", vat_on_sales: "5.00", vat_on_fees: "0.75",
  lines_without_vat_facts: 0, balance: "passed", ...more,
});
const row = (ref: string, more: Partial<AnalyticsStatement> = {}): AnalyticsStatement => ({
  id: `id-${ref}`, upload_id: `upload-${ref}`, statement_ref: ref, marketplace: "amazon_ae", account: "Main shop",
  report_type: "amazon_ae_settlement_v2", period_start: "2026-12-01", ended_on: "2026-12-14", is_counted: true,
  not_counted: null, gross_sales: "100.00", net_payout: "82.50", stated_payout: "82.50", difference: "0.00",
  held_amount: "0.00", held_rows: 0, converted_rows: 4, manual_rows: 0, manual_amount: "0.00", typed_amount: "0.00", is_rebuilt: false,
  balance: "passed", payout_list: "not_possible",
  bank: "not_possible", bank_amount: null, deductions: { commission: "15.00", reserve_held: "7.50" }, ...more,
});

const HELD = { held_rows: 1, held_amount: "3.25" };
function report({ from, to, marketplace }: ReportQuery, more: Partial<Data> = {}): Data {
  return {
    currency: "AED", period: { from, to }, previous_period: { from: "2026-11-01", to: "2026-11-30" }, marketplace,
    health: {
      state: "held_rows", statements: 2, balances: { passed: 1, failed: 0, not_possible: 1 }, held_rows: 1,
      uploads_waiting: 1, last_saved_at: "2026-12-24T11:05:00Z",
    },
    figures: {
      gross_sales: { amount: "90071992547409.93", previous: "50.00", change_percent: "65.0", status: "incomplete" },
      net_payout: { amount: "165.00", previous: null, change_percent: null, status: "incomplete" },
      fee_drag: { percent: "15.0", previous: "17.5", status: "incomplete" },
      vat: {
        on_sales: "5.00", on_fees: "0.75", sales_without_vat_facts: "0.00", fees_without_vat_facts: "15.00",
        lines_without_vat_facts: 1, on_sales_lowest: "5.00", on_sales_highest: "5.00", on_fees_lowest: "0.75",
        on_fees_highest: "1.46", withheld: "0.00", status: "incomplete",
        invoiced: { state: "no_invoice", invoices: 0, vat: null, difference: null },
      },
      held: { rows: 1, rows_read: 9, percent: "11.1", previous: null, amount: "3.25", rows_without_amount: 0, status: "incomplete" },
      by_hand: { rows: 0, amount: "0.00", typed_rows: 0, typed_amount: "0.00", rebuilt_statements: 0 },
      bank: { confirmed_statements: 0, statements: 2, amount: null, difference: null },
    },
    points: [point("2026-12-07"), point("2026-12-14", { ...HELD, balance: "not_possible" })], points_are_months: false,
    deductions: [
      { key: "commission", amount: "30.00", percent_of_sales: "15.0" }, { key: "storage", amount: "0.00", percent_of_sales: "0.0" },
      { key: "reserve_held", amount: "15.00", percent_of_sales: "7.5" },
    ],
    vat_on_sales_in_payout: "10.00", statements: [row("S-2", { ...HELD, balance: "not_possible" }), row("S-1")],
    statements_total: 2, latest_statement_on: "2026-12-14", ...more,
  };
}
const empty = (query: ReportQuery, latest: string | null) => {
  const body = report(query, { points: [], statements: [], statements_total: 0, latest_statement_on: latest });
  body.health = { ...body.health, state: "empty", statements: 0, balances: { passed: 0, failed: 0, not_possible: 0 }, held_rows: 0 };
  return body;
};

let asked: ReportQuery[];
let answer: (query: ReportQuery) => Data | null;
beforeEach(() => {
  MotionGlobalConfig.skipAnimations = true;
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  asked = [];
  answer = report;
  mocks.orders = async () => null;
  mocks.answer = async (query) => {
    asked.push(JSON.parse(JSON.stringify(query))); // a key without a value is not sent
    const body = answer(query as ReportQuery);
    return body && checkAnalytics(body);
  };
});
afterEach(cleanup);

function MarketplaceButton() {
  const { setMarketplace } = useFilters();
  return <button onClick={() => setMarketplace("noon")}>Only Noon</button>;
}
const show = () => render(<FiltersProvider><MarketplaceButton /><Analytics /></FiltersProvider>);
const tile = (name: string) => within(screen.getByRole("region", { name }));
const table = () => within(screen.getByRole("region", { name: "Table of statements" })
  .querySelector("table") as HTMLElement);
const press = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));

test("the figures are exact, and held rows are named beside the payout", async () => {
  show();
  await screen.findByRole("region", { name: "Net Payout" });
  tile("Gross Sales").getByText("90,071,992,547,409.93");
  tile("Gross Sales").getByText("65.0%");
  tile("Net Payout").getByText("Incomplete");
  tile("Net Payout").getByText("Without held rows, not profit");
  tile("Effective Fee Drag").getByText("2.5 pts");
  tile("VAT").getByText("1 line unknown");
  tile("Held-Row Rate").getByText("Needs review");
  tile("Held-Row Rate").getByText("1 of 9 rows");
  const warning = screen.getByRole("region", { name: "Before you rely on these figures" });
  within(warning).getByText("1 row held");
  assert.match(warning.textContent!, /AED3\.25 held, not in the net payout/);
  assert.match(warning.textContent!, /1 statement has no total to compare with/);
  screen.getByRole("link", { name: "1 upload not saved yet" });
  assert.match(document.body.textContent!, /Last report saved 24 Dec, 15:05 UAE time/);
});

test("a long explanation is behind a button that works without a mouse", async () => {
  show();
  await screen.findByRole("region", { name: "Net Payout" });
  assert.ok(!screen.queryByText(/Lines whose VAT the reports do not settle/));
  tile("VAT").getByRole("button", { name: "About VAT" }).focus();
  await userEvent.keyboard("{Enter}");
  assert.match(screen.getByRole("dialog").textContent!, /not what was paid to the tax authority/);
  await userEvent.keyboard("{Escape}");
  assert.ok(!screen.queryByRole("dialog"));
});

test("one statement, and none, are said in words", async () => {
  answer = (query) => report(query, { points: [point("2026-12-14")], statements: [row("S-1")], statements_total: 1 });
  show();
  const health = within(await screen.findByRole("region", { name: "Data Health" }));
  health.getByText("Only statement");
  assert.ok(!health.queryByRole("button"), "a list of one has nothing to pick");
  answer = (query) => {
    const body = report(query, { points: [], statements: [], statements_total: 0 });
    body.figures.held = { ...body.figures.held, rows: 0, rows_read: 0, percent: null, amount: "0.00" };
    return body;
  };
  await press("Only Noon");
  await health.findByText(/No rows were read in this range/);
  await screen.findByText(/there is no payout to draw/);
});

test("nothing is flagged when every statement matches", async () => {
  answer = (query) => {
    const body = report(query, { points: [point("2026-12-14")], statements: [row("S-1")], statements_total: 1 });
    body.health = { ...body.health, state: "matched", balances: { passed: 1, failed: 0, not_possible: 0 }, held_rows: 0 };
    body.figures.held = { ...body.figures.held, rows: 0, percent: "0.0", amount: "0.00", status: "complete" };
    return body;
  };
  show();
  await screen.findByRole("region", { name: "Net Payout" });
  screen.getByText("Matched to statement");
  tile("Held-Row Rate").getByText("Nothing held");
  assert.ok(!screen.queryByRole("region", { name: "Before you rely on these figures" }));
  assert.ok(table().getAllByText("Matches").length > 0);
});

test("held rows are named even if every statement matches", async () => {
  answer = (query) => {
    const body = report(query);
    body.health.balances = { passed: 2, failed: 0, not_possible: 0 };
    body.figures.held.amount = "0.00";
    return body;
  };
  show();
  const warning = await screen.findByRole("region", { name: "Before you rely on these figures" });
  within(warning).getByText("Held rows are in none of the figures.");
});

test("rows decided by hand, typed amounts and rebuilds are badged", async () => {
  answer = (query) => {
    const body = report(query, { statements: [
      row("S-2", { manual_rows: 2, manual_amount: "18.00", typed_amount: "20.00" }), row("S-1", { is_rebuilt: true }),
    ] });
    body.figures.by_hand = { rows: 2, amount: "18.00", typed_rows: 1, typed_amount: "20.00", rebuilt_statements: 1 };
    return body;
  };
  show();
  await screen.findByRole("region", { name: "Net Payout" });
  const [, byHand, rebuilt] = table().getAllByRole("row");
  within(byHand).getByText("2 rows by hand");
  assert.match(byHand.textContent!, /AED20\.00 typed in, not checked/);
  assert.ok(!within(byHand).queryByText("Rebuilt"));
  within(rebuilt).getByText("Rebuilt");
  assert.ok(!within(rebuilt).queryByText(/by hand|typed in/));
  const before = screen.getByRole("region", { name: "Before you rely on these figures" });
  within(before).getByText("2 rows decided by hand");
  within(before).getByText("1 rebuilt");
  assert.match(before.textContent!, /AED20\.00 was typed in .* No check counts it\./);
});

test("the table badges every statement and links to its details", async () => {
  answer = (query) => report(query, {
    statements: [
      row("S-2", { ...HELD, balance: "not_possible" }), row("S-3", { balance: "passed", payout_list: "failed", difference: "-0.50" }),
      row("S-4", { id: null, statement_ref: null, is_counted: false, not_counted: "orders" }), row("S-1"),
    ],
  });
  show();
  await screen.findByRole("region", { name: "Net Payout" });
  const cells = (name: string) => table().getByText(name).closest("tr")!.textContent!;
  assert.match(cells("S-2"), /Cannot be checked.*1 row held.*AED3\.25 held/);
  assert.match(cells("S-3"), /Does not match.*Difference AED−0\.50/);
  assert.match(cells("S-1"), /Matches.*4 rows, none held/);
  assert.match(cells("Orders"), /Not added up: orders, not payouts.*Not counted.*Not checked/);
  assert.equal(table().getByRole("link", { name: "Details of S-2" }).getAttribute("href"), "/uploads?result=upload-S-2");
});

test("picking a date narrows the page, and the trend keeps the whole range", async () => {
  show();
  await userEvent.click(await screen.findByRole("radio", { name: "Table" }));
  answer = (query) => (query.from === "2026-12-14" ? report(query, { statements: [row("S-9")], statements_total: 1 }) : report(query));
  await press("14 Dec 2026");
  await table().findByText("S-9");
  assert.deepEqual(asked.at(-1), { from: "2026-12-14", to: "2026-12-14", marketplace: "all" });
  screen.getByRole("button", { name: "7 Dec 2026" });
  assert.equal(screen.getByRole("button", { name: "14 Dec 2026" }).getAttribute("aria-pressed"), "true");
  assert.ok(!screen.queryByText("65.0%"), "one day is not compared with the day before");
  await press("Back to the whole range");
  await table().findByText("S-1");
});

test("a picked date is forgotten when the filters change", async () => {
  show();
  await userEvent.click(await screen.findByRole("radio", { name: "Table" }));
  await press("14 Dec 2026");
  await press("Only Noon");
  await waitFor(() => assert.equal(asked.at(-1)!.marketplace, "noon"));
  // Not "a range of more than one day": on the first of a month, this month is one day
  assert.notEqual(asked.at(-1)!.from, "2026-12-14");
  assert.ok(!screen.queryByRole("button", { name: "Back to the whole range" }));
});

test("picking a deduction or a statement changes the table", async () => {
  show();
  await userEvent.click(await screen.findByRole("button", { name: /^Commission/ }));
  table().getByRole("columnheader", { name: "Commission" });
  assert.equal(table().getAllByText("15.00").length, 2);
  assert.ok(!screen.queryByRole("button", { name: /^Storage/ }), "nothing was taken for it");
  await userEvent.click(await screen.findByRole("button", { name: /^S-1/ }));
  assert.ok(!table().queryByText("S-2"));
  await press("Show every statement");
  table().getByText("S-2");
  await press("Hide commission");
  assert.ok(!table().queryByRole("columnheader", { name: "Commission" }));
});

test("an empty range leads to the latest statement", async () => {
  answer = (query) => (query.from === "2026-03-01" ? report(query) : empty(query, "2026-03-14"));
  show();
  await screen.findByText("No statement ended in this range");
  assert.ok(!screen.queryByRole("region", { name: "Net Payout" }), "no zeros that look like figures");
  await press("Show that month");
  await screen.findByRole("region", { name: "Net Payout" });
  assert.deepEqual(asked.at(-1), { from: "2026-03-01", to: "2026-03-14", marketplace: "all" });
});

test("a new organization is sent to Uploads", async () => {
  answer = (query) => empty(query, null);
  show();
  await screen.findByText("No statements yet");
  assert.equal(screen.getByRole("link", { name: "Upload a report" }).getAttribute("href"), "/uploads");
});

test("sample data has no statements and gets no made-up figures", async () => {
  answer = () => null;
  show();
  await screen.findByText("Analytics needs saved statements");
});

test("a failure replaces the old figures, and can be tried again", async () => {
  show();
  await screen.findByRole("region", { name: "Net Payout" });
  answer = () => { throw new Error("The server did not answer."); };
  await press("Only Noon");
  within(await screen.findByRole("alert")).getByText("The server did not answer.");
  assert.ok(!screen.queryByRole("region", { name: "Net Payout" }));
  answer = report;
  await press("Try again");
  await screen.findByRole("region", { name: "Net Payout" });
});

test("one try brings back the figures and the orders after both failed", async () => {
  mocks.orders = async () => { throw new Error("The server did not answer."); };
  answer = () => { throw new Error("The server did not answer."); };
  show();
  await screen.findByRole("alert");
  mocks.orders = async (query) => checkOrders(ordersPage(query as OrdersQuery));
  answer = report;
  await press("Try again");
  await screen.findByRole("region", { name: "Net Payout" });
  await screen.findByRole("button", { name: /^Awaiting payout/ });
  assert.equal(screen.queryByRole("alert"), null);
});

test("a figure that is not an exact string is refused", () => {
  const query = { from: "2026-12-01", to: "2026-12-24", marketplace: "all" } as const;
  const wrong = (change: (body: Data) => void) => {
    const body = report(query);
    change(body);
    assert.throws(() => checkAnalytics(body), /unexpected value/);
  };
  checkAnalytics(report(query));
  wrong((body) => { body.figures.net_payout.amount = 165 as unknown as string; });
  wrong((body) => { body.figures.fee_drag.percent = "15"; });
  wrong((body) => { body.points[0].net_payout = "1E+3"; });
  wrong((body) => { body.points[0].balance = null as unknown as "passed"; });
  wrong((body) => { body.statements[0].deductions = { gifts: 1 } as object; });
  wrong((body) => { body.statements[0].held_rows = -1; });
  wrong((body) => { body.statements[0].marketplace = "ebay" as "noon"; });
});

test("codes of a newer server become a safe answer, and never a match or a lost amount", async () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  answer = (query) => {
    const body = report(query);
    body.health.state = "live" as "matched";
    body.figures.net_payout.status = "verified" as "matched";
    body.points[0].balance = "fine" as "passed";
    body.deductions.push({ key: "gifts" as "refunds", amount: "1.10", percent_of_sales: "0.1" });
    body.deductions.push({ key: "tips" as "refunds", amount: "2.20", percent_of_sales: "0.1" });
    body.statements = [row("S-1", { balance: "fine" as "passed", deductions: { gifts: "1.10", tips: "2.20" } as object })];
    return body;
  };
  show();
  await screen.findByRole("region", { name: "Net Payout" });
  tile("Net Payout").getByText("Incomplete");
  assert.ok(table().getAllByText("Cannot be checked").length > 0);
  assert.ok(!table().queryByText("Matches"));
  await press(/^Not known to this page/);
  assert.equal(table().getAllByText("3.30").length, 1);
  assert.ok(warn.mock.calls.length > 0);
  assert.deepEqual(JSON.parse(warn.mock.calls[0][0]), {
    event: "unknown_api_code", field: "health.state", code: "live", used: "cannot_check",
  });
  assert.ok(!warn.mock.calls.flat().some((text) => /1\.10|S-1/.test(text)), "and no amount or number is logged");
  warn.mockRestore();
});

test("the bounds, the VAT that was kept and the bank are named for what they are", async () => {
  show();
  const vat = await screen.findByRole("region", { name: "VAT in the Reports" });
  assert.match(vat.textContent!, /VAT in fees is betweenAED0\.75 and AED1\.46/);
  assert.doesNotMatch(vat.textContent!, /VAT held/);
  within(screen.getByRole("region", { name: "From Gross Sales to Payout" })).getByText("Not confirmed yet");
  answer = (query) => {
    const body = report(query);
    body.figures.vat.withheld = "5.50";
    body.figures.bank = { confirmed_statements: 1, statements: 2, amount: "82.00", difference: "-0.50" };
    return body;
  };
  await press("Only Noon");
  await screen.findByText("VAT held");
  assert.match(vat.textContent!, /do not show whether it was paid to the tax authority/);
  const steps = screen.getByRole("region", { name: "From Gross Sales to Payout" }).textContent!;
  assert.match(steps, /Confirmed at the bankAED82\.00.*for 1 of 2 statementsAED−0\.50/);
});

test("the badges of a period, and the change of a share", () => {
  const labels = (more: Partial<AnalyticsPoint>) => warnings(point("2026-12-14", more)).map(({ label }) => label);
  assert.deepEqual(labels({}), []);
  assert.deepEqual(labels({ held_rows: 2 }), ["2 rows held"]);
  assert.deepEqual(labels({ balance: "not_possible" }), ["Cannot be checked"]);
  assert.deepEqual(labels({ held_rows: 1, balance: "failed" }), ["1 row held", "Does not match"]);
  assert.deepEqual(labels({ balance: "not_possible", statements: 0 }), [], "orders have nothing to match");
  assert.deepEqual(pointsOf("15.0", "14.7"), { direction: "up", text: "0.3 pts" });
  assert.deepEqual(pointsOf("9.9", "20.0"), { direction: "down", text: "10.1 pts" });
  assert.equal(pointsOf(null, "1.0"), null);
});

const STAGES = ["settled", "refunded", "refund_pending", "awaiting_payout", "unverified"] as const;
const ordersPage = ({ from, to, marketplace }: ReportQuery) => ({
  currency: "AED", period: { from, to }, marketplace, items: [], total: 0, offset: 0,
  strip: {
    net_payout: "0.00", without_order: "0.00", reserve_held: "0.00", matches: [], lists: [],
    stages: STAGES.map((stage) => ({
      stage, items: stage === "awaiting_payout" ? 2 : 0, net_in_range: "0.00", order_price: "70.00", refund_total: "0.00", refund_requested: "0.00",
    })),
  },
});

test("a statement leads to its orders, and a failing list leaves the figures up", async () => {
  const queries: OrdersQuery[] = [];
  mocks.orders = async (query) => {
    queries.push(query as OrdersQuery);
    return checkOrders(ordersPage(query as OrdersQuery));
  };
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Orders of S-1" }));
  await screen.findByRole("button", { name: "Remove filter Statement S-1" });
  await waitFor(() => assert.equal(queries.at(-1)!.statementId, "id-S-1"));
  mocks.orders = async () => { throw new Error("No answer."); };
  await press("Only Noon");
  await screen.findByText(/The orders could not be loaded\. No answer\./);
  tile("Net Payout").getByText("Incomplete");
});

test("orders that wait are shown in a range without a statement", async () => {
  answer = (query) => empty(query, null);
  mocks.orders = async (query) => checkOrders(ordersPage(query as OrdersQuery));
  show();
  await screen.findByRole("heading", { name: "No statements yet" });
  await screen.findByRole("button", { name: /^Awaiting payout/ });
});

test("VAT is in three tiers, and an invoice is no proof of a payment to the tax authority", async () => {
  show();
  const tier = (name: string) => screen.getByRole("region", { name }).textContent!;
  await screen.findByRole("region", { name: "Checked with tax invoices" });
  assert.match(tier("Reported in the exports"), /VAT on salesAED5\.00VAT in feesAED0\.75/);
  assert.match(tier("Checked with tax invoices"), /No tax invoice saved/);
  assert.match(tier("Incomplete, so a range"), /Unknown for 1 line/);
  answer = (query) => {
    const body = report(query);
    body.figures.vat.invoiced = { state: "differs", invoices: 2, vat: "0.70", difference: "-0.05" };
    return body;
  };
  await press("Only Noon");
  await waitFor(() => assert.match(tier("Checked with tax invoices"),
    /Does not match2 invoices state AED0\.70 of VAT in fees\. That differs from the statements by AED−0\.05.*does not show what was paid to the tax authority/));
});
