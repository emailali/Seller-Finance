// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, test, vi } from "vitest";
import { FLAG_KINDS } from "@/lib/codes";
import type { ReportQuery } from "@/lib/api";
import type { AdvisorFlag, Metric, OverviewResponse } from "@/lib/types";

const mocks = vi.hoisted(() => ({
  overview: null as unknown as (query: unknown) => Promise<unknown>, flags: null as unknown as (query: unknown) => Promise<unknown>,
}));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  api: { getCurrencies: async () => ({ current: "AED", saved: [{ currency: "AED", reports: 1, expenses: 0 }] }), getOverview: (query: unknown) => mocks.overview(query), listAdvisorFlags: (query: unknown) => mocks.flags(query) },
}));
vi.mock("@/components/expenses/expense-provider", () => ({
  useExpenses: () => ({ entries: [], currency: "AED", loadError: null, periodTotals: { actual_operating_total: "10.00" } }),
}));
// The chart is loaded when it is needed. Its own test is below.
vi.mock("next/dynamic", () => ({ default: () => () => null }));

import { FiltersProvider } from "@/components/layout/filters-provider";
import { checkFlags, checkOverview } from "@/lib/contract";
import { flagText } from "@/lib/overview";
import { AdvisorFlags } from "./advisor-flags";
import { Overview } from "./overview";
import PerformanceChart from "./performance-chart";

const range = (lowest: string, highest = lowest) => ({ lowest, highest, amount: lowest === highest ? lowest : null });
const metric = (figure: ReturnType<typeof range>, reasons: Metric["reasons"], status: Metric["status"] = "incomplete"): Metric =>
  ({ ...figure, status, reasons });
const point = (day: string, low: string, high: string) => ({
  from: day, to: day, sales: range("800.00"), marketplace_costs: range("180.00", "190.95"), contribution: range(low, high),
  status: "incomplete" as const,
});
/** The month that tests/backend/test_profit_errors.py works out by hand. */
const month = ({ from, to, marketplace }: ReportQuery, more: Partial<OverviewResponse> = {}): OverviewResponse => ({
  currency: "AED", is_sample: false, period: { from, to }, marketplace, statements: 2, latest_statement_on: "2026-01-31",
  lines_without_vat_facts: 4, held_rows: 1,
  net_sales_ex_vat: metric(range("1276.19", "1300.00"), ["held_rows", "vat_unknown"]),
  marketplace_costs: metric(range("230.00", "240.95"), ["held_rows", "vat_unknown"]),
  contribution_after_marketplace_costs: metric(range("1035.24", "1070.00"), ["held_rows", "vat_unknown", "cannot_check"]),
  expected_payout: metric(range("1017.50"), ["held_rows"]),
  points: [point("2026-01-14", "609.05", "620.00"), point("2026-01-31", "426.19", "450.00")], points_are_months: false,
  payout_bridge: [
    { key: "contribution", ...range("1035.24", "1070.00") }, { key: "vat_collected", ...range("40.00", "63.81") },
    { key: "vat_on_fees", ...range("-12.50", "-1.55") }, { key: "before_reserves", ...range("1097.50") },
    { key: "reserve_held", ...range("-80.00") }, { key: "reserve_released", ...range("0.00") },
    { key: "adjustments", ...range("0.00") }, { key: "payout", ...range("1017.50") },
  ],
  ...more,
});
const flag = (kind: AdvisorFlag["kind"], more: Partial<AdvisorFlag> = {}): AdvisorFlag => ({
  kind, check: null, status: "incomplete", count: 2, other_count: 0, amount: null, names: [], target: null, ...more,
});

const show = (page = <Overview />) => {
  render(<FiltersProvider>{page}</FiltersProvider>);
  return userEvent.setup();
};
const card = (name: string) => within(screen.getByRole("region", { name }));

beforeEach(() => {
  mocks.overview = async (query) => checkOverview(month(query as ReportQuery));
  mocks.flags = async () => checkFlags([flag("quarantined_lines", { count: 1, amount: "3.25", names: ["S-1"], target: "uploads" })]);
});
afterEach(cleanup);

test("a figure that is not known exactly shows both ends, and nothing between them", async () => {
  show();
  await screen.findByText("Net Sales (Ex-VAT)");
  const contribution = card("Contribution after Marketplace Costs");
  contribution.getByText("1,035.24");
  contribution.getByText("1,070.00");
  contribution.getByText("Before COGS and your expenses");
  contribution.getByText("Incomplete");
  contribution.getByText(/1 row held for review, not in this figure/);
  card("Expected Payout").getByText("1,017.50");
  assert.ok(!screen.queryByText("1,052.62"), "the middle would be a guess");
  assert.ok(!document.body.textContent?.match(/net profit|verified/i));
});

test("the other reasons are one tap away", async () => {
  const user = show();
  await screen.findByText("Net Sales (Ex-VAT)");
  await user.click(screen.getByRole("button", { name: "About Contribution after Marketplace Costs" }));
  const note = within(await screen.findByRole("dialog"));
  note.getByText(/VAT not known for 4 lines, so this is a range/);
  note.getByText(/Cannot be checked/);
  note.getByText(/It is not a profit/);
});

test("the bridge leads to the payout, with an exact sum behind the ranges", async () => {
  show();
  const bridge = within(await screen.findByRole("region", { name: "Profit-to-Payout Bridge" }));
  bridge.getByText("Explanation only, not proof of profit");
  const sum = bridge.getByText("Together, whatever the VAT is").parentElement!;
  within(sum).getByText("1,097.50");
  assert.equal(bridge.getAllByRole("definition").length, 8);
  await userEvent.click(bridge.getByRole("button", { name: "About the ranges in this bridge" }));
  await screen.findByText(/the ranges move\s+together/);
});

test("a range without a statement shows no zero, and offers the last month that has one", async () => {
  const asked: ReportQuery[] = [];
  mocks.overview = async (query) => {
    asked.push(query as ReportQuery);
    return checkOverview(month(query as ReportQuery, asked.length === 1 ? { statements: 0, points: [] } : {}));
  };
  const user = show();
  await screen.findByText("No statement ended in this range");
  assert.ok(!screen.queryByText("Expected Payout"));
  card("Total Off-Platform Expenses").getByText("10.00");
  await user.click(screen.getByRole("button", { name: "Show that month" }));
  await screen.findByText("Expected Payout");
  assert.deepEqual([asked[1].from, asked[1].to], ["2026-01-01", "2026-01-31"]);
});

test("a failure of the flags leaves the figures, and a failure of the figures shows none", async () => {
  mocks.flags = async () => { throw new Error("The server did not answer."); };
  show();
  await screen.findByText(/Flags could not be loaded/);
  screen.getByText("Expected Payout");
  cleanup();
  mocks.overview = async () => { throw new Error("The server did not answer."); };
  show();
  await screen.findByText("The overview could not be loaded");
  assert.ok(!screen.queryByText("1,017.50"));
});

test("a contribution below zero is said in words", async () => {
  mocks.overview = async (query) => checkOverview(month(query as ReportQuery, {
    contribution_after_marketplace_costs: metric(range("-5.00", "2.00"), ["vat_unknown"]),
    expected_payout: metric(range("-7.00"), [], "matched"),
  }));
  show();
  await screen.findByText("Could be negative");
  card("Expected Payout").getByText("Negative");
});

// Flags

test("flags ask for the range on screen, and link to the place that explains them", async () => {
  const asked: unknown[] = [];
  mocks.flags = async (query) => {
    asked.push(JSON.parse(JSON.stringify(query)));
    return checkFlags([
      flag("quarantined_lines", { count: 1, amount: "3.25", names: ["S-1"], target: "uploads" }),
      flag("needs_orders_export", { target: "unmatched_orders" }), flag("missing_cogs", { names: ["CUP"], target: "products" }),
    ]);
  };
  show(<AdvisorFlags />);
  await screen.findByText("1 row waits for your review");
  screen.getByText(/AED 3.25 is held and in none of the figures. In S-1./);
  assert.deepEqual(Object.keys(asked[0] as object), ["from", "to", "marketplace"]);
  const links = screen.getAllByRole("link").map((link) => link.getAttribute("href"));
  assert.deepEqual(links, ["/uploads", "/analytics?orders=unmatched", "/products"]);
  screen.getByText(/No contribution after product costs is shown without them/);
});

test("the Overview shows the first eight, and the others on request", async () => {
  mocks.flags = async () => checkFlags(FLAG_KINDS.map((kind) => flag(kind, { amount: "1.00" })));
  const user = show(<AdvisorFlags compact />);
  await screen.findByText("2 statements do not match");
  assert.equal(screen.queryByText("2 payouts not confirmed at your bank"), null);
  await user.click(screen.getByRole("button", { name: `Show ${FLAG_KINDS.length - 8} more` }));
  screen.getByText("2 payouts not confirmed at your bank");
});

test("without flags it says so for this range only", async () => {
  mocks.flags = async () => [];
  show(<AdvisorFlags />);
  await screen.findByText("Nothing in this range needs your review.");
});

test("every flag has words of its own, for one and for many", () => {
  const seen = new Set<string>();
  for (const kind of FLAG_KINDS) {
    for (const count of [0, 1, 2]) {
      const { badge, title, detail } = flagText(flag(kind, { count, other_count: 1, amount: "1.00" }), "AED");
      assert.ok(badge && title && detail, kind);
      assert.ok(!/undefined|null|NaN|\b1 \w+s\b(?! )/.test(`${title} ${detail}`), `${kind}: ${title} ${detail}`);
      if (count === 2) seen.add(title);
    }
  }
  assert.equal(seen.size, FLAG_KINDS.length);
});

// Chart

test("one statement date gives its figures and no trend", async () => {
  render(<PerformanceChart points={[point("2026-01-14", "609.05", "620.00")]} areMonths={false} />);
  screen.getByText(/The chart starts with the second/);
  screen.getByText("609.05");
  assert.equal(screen.queryByRole("radio", { name: "Chart" }), null);
});

test("the table lists both ends of every figure", async () => {
  const user = userEvent.setup();
  render(<PerformanceChart points={month({ from: "2026-01-01", to: "2026-01-31", marketplace: "all" }).points} areMonths={false} />);
  await user.click(screen.getByRole("radio", { name: "Table" }));
  await waitFor(() => screen.getByText("426.19"));
  screen.getByText("450.00");
  assert.equal(screen.getAllByText("180.00").length, 2);
});
