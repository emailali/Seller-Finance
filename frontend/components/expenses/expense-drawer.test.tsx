// @vitest-environment jsdom
import assert from "node:assert/strict";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MotionGlobalConfig } from "framer-motion";
import { afterEach, beforeEach, test, vi } from "vitest";
import { FiltersProvider, useFilters } from "@/components/layout/filters-provider";
import { api, ApiError } from "@/lib/api";
import { addDays, isScheduled, todayInUae } from "@/lib/period";
import type { Expense, ExpenseInput, ExpenseList, ExpenseTotals } from "@/lib/types";
import { ExpenseCalculatorDrawer } from "./expense-calculator-drawer";
import { ExpenseProvider, useExpenses } from "./expense-provider";

function entry(fields: Partial<Expense>): Expense {
  const date = fields.date ?? todayInUae();
  return {
    id: "e1", amount: "500.00", vat_amount: null, description: "Phone cases, 200 units", date,
    category: "Other", note: "", treatment: "excluded_inventory", currency: "AED",
    created_at: "2026-12-01T00:00:00Z", is_sample: false, reversal_of: null,
    is_scheduled: isScheduled(date, todayInUae()), version: 1, ...fields,
  };
}

/** Totals that match no sum of the entries, so a test notices if the browser adds them up itself. */
const TOTALS: ExpenseTotals = {
  actual_operating_total: "111.11", actual_excluded_inventory_total: "22.22",
  upcoming_operating_total: "3333.33", upcoming_excluded_inventory_total: "44.44",
};
const listOf = (expenses: Expense[], totals: Partial<ExpenseTotals> = {}): ExpenseList =>
  ({ currency: "AED", expenses, totals: { ...TOTALS, ...totals } });

function OpenButton() {
  const { openDrawer } = useExpenses();
  const { setPreset } = useFilters();
  return (
    <>
      <button onClick={openDrawer}>Open</button>
      <button onClick={() => setPreset("last-month")}>Last month</button>
    </>
  );
}

async function openDrawer(preset?: "Last month") {
  const user = userEvent.setup();
  render(
    <FiltersProvider>
      <ExpenseProvider><OpenButton /><ExpenseCalculatorDrawer /></ExpenseProvider>
    </FiltersProvider>,
  );
  if (preset) await user.click(screen.getByText(preset));
  await user.click(screen.getByText("Open"));
  return { user, drawer: within(await screen.findByRole("dialog")) };
}

async function edit(entries: Expense[]) {
  vi.spyOn(api, "listExpenses").mockResolvedValue(listOf(entries));
  const update = vi.spyOn(api, "updateExpense").mockImplementation(async (id, input) => entry({ id, ...input }));
  const { user, drawer } = await openDrawer();
  await user.click(await drawer.findByRole("button", { name: /^Actions for/ }));
  await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
  const save = async (): Promise<ExpenseInput> => {
    await user.click(drawer.getByRole("button", { name: "Save changes" }));
    await waitFor(() => assert.equal(update.mock.calls.length, 1));
    return update.mock.calls[0][1];
  };
  return { user, drawer, save };
}

beforeEach(() => {
  MotionGlobalConfig.skipAnimations = true;
  // jsdom has none of these, and the drawer needs them.
  vi.stubGlobal("scrollTo", () => {});
  Element.prototype.scrollIntoView = () => {};
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

test("editing an excluded inventory entry keeps it excluded", async () => {
  const { user, drawer, save } = await edit([entry({})]);
  await user.type(drawer.getByLabelText("Note"), "paid by card");
  const saved = await save();
  assert.equal(saved.note, "paid by card");
  assert.equal(saved.treatment, "excluded_inventory");
});

test("removing the inventory wording does not include the entry", async () => {
  const { user, drawer, save } = await edit([entry({ description: "Stock from supplier" })]);
  await user.clear(drawer.getByLabelText("What was it for?"));
  await user.type(drawer.getByLabelText("What was it for?"), "Phone cases");
  assert.equal((await save()).treatment, "excluded_inventory");
});

test("pasting inventory wording into an ordinary expense starts on exclude", async () => {
  const { user, drawer, save } = await edit([entry({ description: "Listing software", treatment: "operating" })]);
  await user.tripleClick(drawer.getByLabelText("What was it for?"));
  await user.paste("Stock from supplier");
  assert.equal(drawer.getByRole("radio", { name: "Inventory: exclude" }).getAttribute("aria-checked"), "true");
  assert.equal((await save()).treatment, "excluded_inventory");
});

test("a person can still include an entry on purpose", async () => {
  const { user, drawer, save } = await edit([entry({})]);
  await user.click(drawer.getByRole("radio", { name: "Expense: include" }));
  assert.equal((await save()).treatment, "operating");
});

const total = (drawer: ReturnType<typeof within>) =>
  drawer.getByText("Total Operating Expenses").parentElement?.textContent ?? "";

test("a failed expense load never shows a zero total", async () => {
  vi.spyOn(api, "listExpenses").mockRejectedValue(new Error("db down"));
  const { drawer } = await openDrawer();
  await drawer.findByText(/could not be loaded/);
  assert.match(total(drawer), /Not available/);
  assert.ok(!drawer.queryByText(/0\.00/));
});

test("a pending load shows no total, and an empty ledger shows a real zero", async () => {
  let finish: (list: ExpenseList) => void = () => {};
  vi.spyOn(api, "listExpenses").mockReturnValue(new Promise((resolve) => { finish = resolve; }));
  const { drawer } = await openDrawer();
  assert.match(total(drawer), /Loading/);
  finish(listOf([], { actual_operating_total: "0.00" }));
  await waitFor(() => assert.match(total(drawer), /0\.00/));
});

const footer = (drawer: ReturnType<typeof within>, label: RegExp) =>
  drawer.getByText(label).closest("div")?.textContent ?? "";
const future = () => addDays(todayInUae(), 40);

test("a scheduled expense is tagged and has its own subtotal, also under All dates", async () => {
  vi.spyOn(api, "listExpenses").mockImplementation(async (period) => listOf([
    entry({ id: "now", amount: "100.00", description: "Mailer bags", treatment: "operating" }),
    entry({ id: "later", amount: "8500.00", description: "Rent cheque", treatment: "operating", date: future() }),
    entry({ id: "stock", amount: "40.00", date: future() }),
  ], period ? {} : { actual_operating_total: "999.99" }));
  const { user, drawer } = await openDrawer();
  const check = async (operating: RegExp) => {
    await waitFor(() => assert.match(total(drawer), operating));
    assert.match(footer(drawer, /^Upcoming Expenses/), /\(1\).*3,333\.33/);
    assert.match(footer(drawer, /^Upcoming Inventory/), /\(1\).*44\.44/);
    assert.match(footer(drawer, /^Excluded Inventory Items/), /\(0\).*22\.22/);
    assert.equal(drawer.getAllByText("Scheduled / Future").length, 2);
  };
  await drawer.findByText("Rent cheque");
  await check(/111\.11/);
  await user.click(drawer.getByRole("radio", { name: "All dates" }));
  await check(/999\.99/);
});

test("reversing a scheduled expense keeps the reversal out of today's actuals", async () => {
  const date = future();
  vi.spyOn(api, "listExpenses").mockResolvedValue(listOf([entry({ treatment: "operating", date })]));
  const reverse = vi.spyOn(api, "reverseExpense").mockResolvedValue(entry({}));
  const { user, drawer } = await openDrawer();
  await user.click(await drawer.findByRole("button", { name: /^Actions for/ }));
  await user.click(await screen.findByRole("menuitem", { name: "Reverse" }));
  assert.deepEqual(reverse.mock.calls.map(([id, sent]) => [id, sent]), [["e1", date]]);
});

test("a scheduled expense becomes an actual at midnight in the UAE, in a tab left open", async () => {
  vi.useFakeTimers({ now: new Date("2026-12-31T19:58:00Z"), shouldAdvanceTime: true });
  // The server moves the entry over. The tab has to ask again by itself.
  vi.spyOn(api, "listExpenses").mockImplementation(async () =>
    listOf(
      [entry({ amount: "8500.00", treatment: "operating", date: "2027-01-01" })],
      { actual_operating_total: todayInUae() === "2027-01-01" ? "8500.00" : "0.00" },
    ));
  const { drawer } = await openDrawer();
  await drawer.findByText("Scheduled / Future");
  assert.doesNotMatch(total(drawer), /8,500/);
  await act(async () => { await vi.advanceTimersByTimeAsync(4 * 60_000); });
  assert.match(total(drawer), /8,500\.00/);
  assert.ok(!drawer.queryByText("Scheduled / Future"));
});

test("midnight is noticed also when the selected dates stay the same", async () => {
  vi.useFakeTimers({ now: new Date("2026-12-15T19:58:00Z"), shouldAdvanceTime: true });
  vi.spyOn(api, "listExpenses").mockImplementation(async () =>
    listOf([entry({ treatment: "operating", date: "2026-12-16" })]));
  const { drawer } = await openDrawer("Last month");
  await drawer.findByText("Scheduled / Future");
  await act(async () => { await vi.advanceTimersByTimeAsync(4 * 60_000); });
  assert.ok(!drawer.queryByText("Scheduled / Future"));
  assert.match(total(drawer), /111\.11/);
});

/* ---------- Saving once, versions and VAT ---------- */

const type = async (user: ReturnType<typeof userEvent.setup>, field: HTMLElement, text: string) => {
  await user.clear(field);
  if (text) await user.type(field, text);
};

async function add() {
  vi.spyOn(api, "listExpenses").mockResolvedValue(listOf([]));
  const create = vi.spyOn(api, "createExpense").mockImplementation(async (input) => entry(input));
  const { user, drawer } = await openDrawer();
  await user.type(drawer.getByLabelText("Amount (AED)"), "105");
  await user.type(drawer.getByLabelText("What was it for?"), "Office rent");
  const press = () => user.click(drawer.getByRole("button", { name: "Add expense" }));
  return { user, drawer, create, press };
}

test("a retry sends the same key, and the next entry gets a new one", async () => {
  const { user, drawer, create, press } = await add();
  create.mockRejectedValueOnce(new ApiError("The server did not answer.", 0));
  await press();
  await drawer.findByText(/did not answer/);
  await press();
  await drawer.findByText(/^Added/);
  await user.type(drawer.getByLabelText("Amount (AED)"), "105");
  await user.type(drawer.getByLabelText("What was it for?"), "Office rent");
  await press();
  await waitFor(() => assert.equal(create.mock.calls.length, 3));
  const keys = create.mock.calls.map(([, key]) => key);
  assert.match(keys[0], /^[0-9a-f-]{36}$/);
  assert.equal(keys[1], keys[0]);
  assert.notEqual(keys[2], keys[0]);
});

test("the key survives closing the drawer", async () => {
  const { user, drawer, create, press } = await add();
  create.mockRejectedValueOnce(new ApiError("The server did not answer.", 0));
  await press();
  await drawer.findByText(/did not answer/);
  await user.click(drawer.getByRole("button", { name: "Close Expense Calculator" }));
  await waitFor(() => assert.ok(!screen.queryByRole("dialog")));
  await user.click(screen.getByText("Open"));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Add expense" }));
  await waitFor(() => assert.equal(create.mock.calls.length, 2));
  assert.equal(create.mock.calls[1][1], create.mock.calls[0][1]);
});

test("an entry that turns out to be saved already is shown, and the form keeps what was typed", async () => {
  const { drawer, create, press } = await add();
  create.mockRejectedValueOnce(new ApiError("This entry was already saved with different details.", 409));
  const loads = vi.mocked(api.listExpenses).mock.calls.length;
  await press();
  await drawer.findByText(/already saved/);
  await waitFor(() => assert.ok(vi.mocked(api.listExpenses).mock.calls.length > loads));
  assert.equal((drawer.getByLabelText("What was it for?") as HTMLInputElement).value, "Office rent");
  await press();
  await waitFor(() => assert.equal(create.mock.calls.length, 2));
  assert.notEqual(create.mock.calls[1][1], create.mock.calls[0][1]);
});

test("a retried reversal sends the same key and date", async () => {
  vi.spyOn(api, "listExpenses").mockResolvedValue(listOf([entry({})]));
  const reverse = vi.spyOn(api, "reverseExpense")
    .mockRejectedValueOnce(new ApiError("The server did not answer.", 0))
    .mockRejectedValueOnce(new ApiError("This entry has already been reversed.", 409))
    .mockResolvedValue(entry({}));
  const { user, drawer } = await openDrawer();
  for (let attempt = 1; attempt <= 3; attempt++) {
    await user.click(await drawer.findByRole("button", { name: /^Actions for/ }));
    await user.click(await screen.findByRole("menuitem", { name: "Reverse" }));
    await waitFor(() => assert.equal(reverse.mock.calls.length, attempt));
  }
  const [first, second, third] = reverse.mock.calls;
  assert.deepEqual(second, first);
  assert.notEqual(third[2], first[2], "the server answered, so this is a new attempt");
});

test("an edit sends the version it started from", async () => {
  const { save } = await edit([entry({ version: 7 })]);
  await save();
  assert.equal(vi.mocked(api.updateExpense).mock.calls[0][2], 7);
});

test("an edit conflict keeps the typed text until the person loads the saved entry", async () => {
  const { user, drawer } = await edit([entry({ version: 1 })]);
  vi.mocked(api.updateExpense).mockRejectedValueOnce(new ApiError("Someone else changed this entry.", 409));
  vi.mocked(api.listExpenses).mockResolvedValue(listOf([entry({ version: 2, amount: "650.00", note: "Theirs" })]));
  const note = drawer.getByLabelText("Note") as HTMLTextAreaElement;
  await user.type(note, "Mine");
  await user.click(drawer.getByRole("button", { name: "Save changes" }));
  await drawer.findByText(/Someone else changed/);
  assert.equal(note.value, "Mine");
  await user.click(drawer.getByRole("button", { name: "Load the saved entry" }));
  await waitFor(() => assert.equal(note.value, "Theirs"));
  await user.click(drawer.getByRole("button", { name: "Save changes" }));
  await waitFor(() => assert.equal(vi.mocked(api.updateExpense).mock.calls.length, 2));
  assert.equal(vi.mocked(api.updateExpense).mock.calls[1][2], 2);
});

test("VAT stays unknown unless a person enters it", async () => {
  const { user, drawer, create, press } = await add();
  await press();
  await drawer.findByText(/^Added/);
  assert.equal(create.mock.calls[0][0].vat_amount, null);

  await user.type(drawer.getByLabelText("Amount (AED)"), "105");
  await user.type(drawer.getByLabelText("What was it for?"), "Office rent");
  await user.click(drawer.getByRole("button", { name: /^Date, category, VAT/ }));
  const vat = drawer.getByLabelText(/^VAT included/) as HTMLInputElement;
  assert.equal(vat.value, "");
  for (const [text, reason] of [["105.01", /cannot be more/], ["1.005", /two decimal/], ["five", /digits only/]] as const) {
    await type(user, vat, text);
    await press();
    await drawer.findByText(reason);
    assert.equal(create.mock.calls.length, 1);
  }
  await type(user, vat, "0");
  await press();
  await waitFor(() => assert.equal(create.mock.calls.length, 2));
  assert.equal(create.mock.calls[1][0].vat_amount, "0.00");
});

test("editing keeps the saved VAT, and clearing it means not known", async () => {
  const { drawer, save } = await edit([entry({ vat_amount: "23.81" })]);
  assert.match(drawer.getByText(/includes VAT/).textContent ?? "", /23\.81/);
  const vat = drawer.getByLabelText(/^VAT included/) as HTMLInputElement;
  assert.equal(vat.value, "23.81");
  assert.equal((await save()).vat_amount, "23.81");
  cleanup();
  vi.restoreAllMocks();
  const second = await edit([entry({ vat_amount: "23.81" })]);
  await second.user.clear(second.drawer.getByLabelText(/^VAT included/));
  assert.equal((await second.save()).vat_amount, null);
});

test("an expense in another currency is kept apart, and the pages follow it", async () => {
  const { user, drawer, create, press } = await add();
  await user.selectOptions(drawer.getByLabelText("Currency"), "USD");
  const amount = drawer.getByLabelText("Amount (USD)");
  await user.clear(amount);
  await user.type(amount, "AED 105");
  await press();
  drawer.getByText("This field is in USD, not in AED.");
  assert.equal(create.mock.calls.length, 0);
  await user.clear(amount);
  await user.type(amount, "105");
  const list = vi.mocked(api.listExpenses);
  await press();
  await drawer.findByText(/Every page now shows USD/);
  assert.equal(create.mock.calls[0][0].currency, "USD");
  await waitFor(() => assert.equal(list.mock.calls.at(-1)![1], "USD"));
});
