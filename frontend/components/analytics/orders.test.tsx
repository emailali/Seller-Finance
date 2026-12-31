// @vitest-environment jsdom
import assert from "node:assert/strict";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, test, vi } from "vitest";
import type { OrdersQuery } from "@/lib/api";
import type { OrderDetail, OrderItem, OrderPage } from "@/lib/types";

const mocks = vi.hoisted(() => ({
  list: null as unknown as (query: unknown) => Promise<unknown>, one: null as unknown as (...args: string[]) => Promise<unknown>,
}));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  api: { getCurrencies: async () => ({ current: "AED", saved: [{ currency: "AED", reports: 1, expenses: 0 }] }), listOrders: (query: unknown) => mocks.list(query), getOrder: (...args: string[]) => mocks.one(...args) },
}));

import { InCurrency } from "@/components/shared/money";
import { checkOrder, checkOrders } from "@/lib/contract";
import { sumAmounts } from "@/lib/money";
import { LifecycleStrip } from "./lifecycle-strip";
import { OrdersTable } from "./orders-table";
import { useOrders } from "./use-orders";

const item = (ref: string, more: Partial<OrderItem> = {}): OrderItem => ({
  marketplace: "amazon_ae", account_id: "shop", account: "Main shop", order_ref: ref, sku: "M-1", other_sku: null, quantity: 1,
  sold_on: "2026-01-05", last_posted_on: "2026-01-06", stage: "settled", stage_reason: null, is_partly_refunded: false,
  match: "exact", match_reasons: [], order_price: "100.00", net_in_range: "85.00", net_total: "85.00", refund_total: "0.00",
  refund_requested: "0.00", held_rows: 0, held_amount: "0.00", manual_rows: 0, is_rebuilt: false, has_conflict: false,
  statements: [{ id: "st-1", statement_ref: "S-1", is_in_range: true }], ...more,
});
const stage = (name: OrderItem["stage"], items: number, net: string, more = {}) => ({
  stage: name, items, net_in_range: net, order_price: "0.00", refund_total: "0.00", refund_requested: "0.00", ...more,
});
const page = (more: Partial<OrderPage> = {}): OrderPage => ({
  currency: "AED", period: { from: "2026-01-01", to: "2026-01-31" }, marketplace: "all",
  strip: {
    net_payout: "185.00", without_order: "-110.00", reserve_held: "80.00",
    stages: [
      stage("settled", 1, "85.00"), stage("refunded", 1, "150.00", { refund_total: "-50.00" }),
      stage("refund_pending", 1, "60.00", { refund_requested: "-100.00" }),
      stage("awaiting_payout", 1, "0.00", { order_price: "70.00" }), stage("unverified", 0, "0.00"),
    ],
    matches: [
      { match: "exact", items: 2, needs_orders_export: 0, net_in_range: "235.00" },
      { match: "probable", items: 0, needs_orders_export: 0, net_in_range: "0.00" },
      { match: "unmatched", items: 2, needs_orders_export: 1, net_in_range: "60.00" },
    ],
    lists: [{ kind: "refund", state: "pending", rows: 1, amount: "-100.00", rows_without_amount: 0 }],
  },
  items: [
    item("404-4", { stage: "awaiting_payout", match: "unmatched", match_reasons: ["not_on_a_statement"], net_in_range: "0.00", net_total: "0.00", statements: [] }),
    item("404-3", { stage: "refund_pending", stage_reason: "refund_requested", match: "unmatched", match_reasons: ["no_orders_export"], order_price: null, held_rows: 1, held_amount: "3.25" }),
    item("404-2", { manual_rows: 1, has_conflict: true, is_rebuilt: true, net_total: "25.00", refund_total: "-60.00", stage: "refunded", is_partly_refunded: true }),
  ],
  total: 3, offset: 0, ...more,
});
const detail: OrderDetail = {
  currency: "AED",
  marketplace: "amazon_ae", account: "Main shop", order_ref: "404-2",
  items: [{
    ...item("404-2", { net_total: "25.00", held_rows: 1, held_amount: "3.25" }),
    steps: [
      { step: "sale", amount: "100.00", manual_amount: "0.00" }, { step: "commission", amount: "-15.00", manual_amount: "-5.00" },
      { step: "refunds", amount: "-60.00", manual_amount: "0.00" },
    ],
    charged: { source: "statement", products: "100.00", shipping: "10.00", vat: null, seller_discounts: "0.00", marketplace_paid: "12.00", buyer_paid: null },
  }],
  statements: [{
    id: "st-1", statement_ref: "S-1", period_start: "2026-01-01", ended_on: "2026-01-14", amount: "25.00", balance: "passed",
    bank: "not_possible", is_bank_confirmed: false, is_rebuilt: true,
  }],
  records: [{ kind: "refund", state: "rejected", status_text: "Denied", record_ref: "R-1", sku: "M-1", label: null, happened_on: "2026-01-20", amount: "-60.00" }],
  held_rows: [
    { upload_id: "up", reason: "unknown_line_type", detail: "The app does not know this label.", label: "Eid Surprise", sku: null, amount: "3.25", decision: null, decided_amount: null, is_adjustment: false },
    { upload_id: "up", reason: "unreadable_amount", detail: "The amount cannot be read.", label: "Fee", sku: null, amount: null, decision: "commission", decided_amount: "-5.00", is_adjustment: true },
  ],
};

let asked: OrdersQuery[];
beforeEach(() => {
  asked = [];
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  mocks.list = async (query) => {
    asked.push(JSON.parse(JSON.stringify(query)));
    return checkOrders(page());
  };
  mocks.one = async () => checkOrder(structuredClone(detail));
});
afterEach(cleanup);

function Both() {
  const orders = useOrders({ from: "2026-01-01", to: "2026-01-31", marketplace: "all" });
  return (
    <>
      {orders.data && <LifecycleStrip strip={orders.data.strip} filters={orders.filters} onFilter={orders.setFilters} />}
      <OrdersTable orders={orders} />
    </>
  );
}
const strip = () => within(screen.getByRole("region", { name: "Where the Money of Your Orders Stands" }));
const row = (ref: string) => screen.getByRole("rowheader", { name: new RegExp(ref) }).closest("tr")!;
const show = async () => {
  render(<InCurrency code="AED"><Both /></InCurrency>);
  await screen.findByRole("region", { name: "Table of orders" });
};

test("the steps add up to the net payout, and each figure says what it is", async () => {
  await show();
  const button = (name: RegExp) => strip().getByRole("button", { name }).textContent!;
  assert.match(button(/^Settled/), /AED85\.001 item, on statements, after fees/);
  assert.match(button(/^Refund pending/), /−100\.001 item, asked for, not deducted yet/);
  assert.match(button(/^Awaiting payout/), /70\.001 item, order value before fees/);
  const { stages, without_order, net_payout } = page().strip;
  assert.equal(sumAmounts([...stages.map((one) => one.net_in_range), without_order]), net_payout);
  strip().getByText(/does not say that your bank received the money/);
  assert.ok((strip().getByRole("button", { name: /^Unverified/ }) as HTMLButtonElement).disabled, "nothing to filter by");
});

test("a step, a match, a word and their chips change the list", async () => {
  await show();
  await userEvent.click(strip().getByRole("button", { name: /^Refunded/ }));
  await waitFor(() => assert.equal(asked.at(-1)!.stage, "refunded"));
  assert.equal(strip().getByRole("button", { name: /^Refunded/ }).getAttribute("aria-pressed"), "true");
  await userEvent.click(strip().getByRole("button", { name: "Unmatched: 2" }));
  await userEvent.type(screen.getByRole("textbox", { name: "Order number or product code" }), " 404-2 {Enter}");
  await waitFor(() => assert.deepEqual(
    [asked.at(-1)!.stage, asked.at(-1)!.match, asked.at(-1)!.search], ["refunded", "unmatched", "404-2"],
  ));
  await userEvent.click(screen.getByRole("button", { name: "Remove filter Refunded" }));
  await waitFor(() => assert.deepEqual([asked.at(-1)!.stage, asked.at(-1)!.match], [undefined, "unmatched"]));
});

test("a row says what is missing, held and decided", async () => {
  await show();
  assert.match(row("404-4").textContent!, /None yet/);
  assert.match(row("404-3").textContent!, /1 row held/);
  assert.match(row("404-3").textContent!, /Needs orders export/);
  assert.match(row("404-3").textContent!, /Not known/, "no order value is not zero");
  assert.match(row("404-2").textContent!, /Your decision over the report.*1 row by hand.*Rebuilt.*Refunded in part/);
  assert.match(row("404-2").textContent!, /In range 85\.00/);
});

test("the drawer shows every step and keeps lists and held rows out of the sum", async () => {
  await show();
  await userEvent.click(screen.getByRole("button", { name: "Every step of 404-2, M-1" }));
  const drawer = within(await screen.findByRole("dialog", { name: "404-2" }));
  const product = (await drawer.findByRole("region", { name: "M-1" })).textContent!;
  assert.match(product, /Paid by the marketplace, not the buyer12\.00/);
  assert.match(product, /Paid by the buyerNot stated/);
  assert.match(product, /CommissionBy hand −5\.00−15\.00/);
  assert.match(product, /Net on statements25\.00/);
  assert.match(product, /Held rows with AED3\.25 are not in this sum/);
  drawer.getByText("Bank not confirmed");
  drawer.getByText("Refunds: Denied");
  drawer.getByText("Typed in: Commission");
  assert.equal(drawer.getAllByRole("link", { name: "See it in its upload" }).length, 1);
  await userEvent.keyboard("{Escape}");
  await waitFor(() => assert.equal(screen.queryByRole("dialog"), null));
});

test("more than one page can be turned", async () => {
  mocks.list = async (query) => {
    asked.push(JSON.parse(JSON.stringify(query)));
    return checkOrders(page({ total: 53, offset: (query as OrdersQuery).offset ?? 0 }));
  };
  await show();
  screen.getByText("1 to 3 of 53");
  await userEvent.click(screen.getByRole("button", { name: "Older orders" }));
  await waitFor(() => assert.equal(asked.at(-1)!.offset, 50));
  await screen.findByText("51 to 53 of 53");
});

test("a failure is said in the table and can be tried again", async () => {
  const { list } = mocks;
  mocks.list = async () => { throw new Error("The server is busy."); };
  render(<InCurrency code="AED"><Both /></InCurrency>);
  assert.match((await screen.findByRole("alert")).textContent!, /The server is busy/);
  mocks.list = list;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  await screen.findByRole("region", { name: "Table of orders" });
});

test("codes of a newer server get a safe name, and a wrong amount is refused", async () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  const odd = JSON.parse(JSON.stringify(page()));
  Object.assign(odd.items[0], { stage: "teleported", stage_reason: "why_not", match: "maybe", match_reasons: ["dreamt", "no_orders_export"] });
  odd.strip.lists[0].kind = "gift";
  const { items, strip: { lists } } = checkOrders(odd);
  assert.deepEqual(
    [items[0].stage, items[0].stage_reason, items[0].match, items[0].match_reasons, lists[0].kind],
    ["unknown", null, "unknown", ["no_orders_export"], "unknown"],
  );
  assert.ok(warn.mock.calls.length > 0);
  mocks.list = async () => ({ ...page(), items });
  await show();
  assert.match(row("404-4").textContent!, /Not known to this page/);
  for (const wrong of [85, "85.001", null]) {
    const broken = JSON.parse(JSON.stringify(page()));
    broken.items[0].net_total = wrong;
    assert.throws(() => checkOrders(broken), /items\.net_total/);
  }
  warn.mockRestore();
});
