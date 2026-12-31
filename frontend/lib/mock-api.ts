import type { FinanceApi } from "./api";
import { checkExpenses } from "./contract";
import { fromFils, negate, rateOfFils, sumAmounts } from "./money";
import { addDays, eachDay, isInPeriod, isScheduled, startOfMonth, todayInUae, type Period } from "./period";
import type { AdvisorFlag, Expense, ExpenseTotals, ExpenseTreatment, Marketplace, OverviewPoint } from "./types";

/** The invented shop sells in the UAE. Entries in another currency are kept apart, as on the server. */
const SAMPLE_CURRENCY = "AED";

/* ---------- Sample report data: deterministic integers, no randomness ---------- */

type Channel = Exclude<Marketplace, "all">;

function hash(text: string): bigint {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  h = Math.imul(h ^ (h >>> 15), 2246822507);
  return BigInt((h ^ (h >>> 13)) >>> 0);
}

const DAILY_SALES: Record<Channel, { base: bigint; spread: bigint }> = {
  amazon_ae: { base: 320_000n, spread: 260_000n },
  noon: { base: 150_000n, spread: 140_000n },
};

function dailyFils(date: string, channel: Channel) {
  const { base, spread } = DAILY_SALES[channel];
  const sales = base + (hash(`${channel}:${date}:sales`) % spread);
  const costRate = 2700n + (hash(`${channel}:${date}:costs`) % 1300n);
  return { sales, costs: rateOfFils(sales, costRate) };
}

const FLAGS: (AdvisorFlag & { marketplace: Marketplace })[] = [
  {
    kind: "quarantined_lines", marketplace: "noon", status: "incomplete", check: null,
    count: 7, other_count: 1, amount: "-84.50", names: ["PAY-2207"], target: "uploads",
  },
  {
    kind: "missing_cogs", marketplace: "all", status: "incomplete", check: null,
    count: 14, other_count: 0, amount: null, names: ["CABLE-USBC-2M", "YOGA-MAT-6MM"], target: null,
  },
  {
    kind: "unconfirmed_payout", marketplace: "amazon_ae", status: "incomplete", check: null,
    count: 2, other_count: 0, amount: "18420.75", names: [], target: null,
  },
];
const exactly = (fils: bigint) => ({ amount: fromFils(fils), lowest: fromFils(fils), highest: fromFils(fils) });

/* ---------- Sample expenses: kept in this browser ---------- */

const STORAGE_KEY = "seller-finance.expenses.v1";
/** Used only while browser storage is blocked. */
let memory: Expense[] | null = null;
const deleted = new Map<string, Expense>();

function seedExpenses(): Expense[] {
  const today = todayInUae();
  const month = startOfMonth(today);
  const lastMonth = startOfMonth(addDays(month, -1));
  const nextMonth = startOfMonth(addDays(month, 31));
  const rows: [string, string, string, Expense["category"], string, Expense["treatment"]?][] = [
    ["8500.00", "Warehouse rent, Al Quoz", month, "Rent", "Monthly"],
    ["6200.00", "Packing staff salaries", month, "Salaries", ""],
    ["367.50", "Listing software", month, "Software", ""],
    ["4300.00", "Stock from supplier, phone cases", month, "Other", "Belongs in COGS", "excluded_inventory"],
    ["8500.00", "Warehouse rent, Al Quoz", lastMonth, "Rent", "Monthly"],
    ["6200.00", "Packing staff salaries", lastMonth, "Salaries", ""],
    ["642.75", "Mailer bags and tape", addDays(lastMonth, 11), "Packaging", ""],
    ["900.00", "Bookkeeper", addDays(lastMonth, 17), "Professional services", ""],
    ["8500.00", "Warehouse rent, Al Quoz", nextMonth, "Rent", "Post-dated cheque"],
  ];
  return rows.map(([amount, description, date, category, note, treatment = "operating"], i) => ({
    id: `sample-${i + 1}`, amount, vat_amount: null, description, date, category, note, treatment,
    created_at: `${date < today ? date : today}T08:00:00.000Z`, is_sample: true, reversal_of: null,
    is_scheduled: isScheduled(date, today), version: 1, currency: SAMPLE_CURRENCY,
  }));
}

/** Entries saved by an older version of this app have no VAT amount, version or currency. */
function complete(entries: Expense[]): Expense[] {
  const today = todayInUae();
  return entries.map((entry) => ({
    ...entry,
    vat_amount: entry.vat_amount ?? null,
    version: entry.version ?? 1,
    currency: entry.currency ?? SAMPLE_CURRENCY,
    is_scheduled: isScheduled(entry.date, today),
  }));
}

function read(): Expense[] {
  // Read storage every time, so a second tab never overwrites this one's entries.
  let stored: string | null = null;
  try {
    stored = window.localStorage.getItem(STORAGE_KEY);
  } catch {
    // Storage is blocked in this browser: entries last until the page reloads.
  }
  if (stored) {
    try {
      return checkExpenses(complete(JSON.parse(stored)));
    } catch {
      window.localStorage.setItem(`${STORAGE_KEY}.unreadable`, stored);
      window.localStorage.removeItem(STORAGE_KEY);
    }
  }
  memory ??= seedExpenses();
  return complete(memory);
}

function write(next: Expense[]) {
  memory = next;
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // See read().
  }
}

function find(id: string): Expense {
  const entry = read().find((e) => e.id === id);
  if (!entry) throw new Error("That entry no longer exists.");
  return entry;
}

function assertNotLocked(entry: Expense) {
  if (entry.reversal_of) return;
  if (read().some((e) => e.reversal_of === entry.id))
    throw new Error("This entry is reversed. Delete its reversal first.");
}

function newEntry(fields: Omit<Expense, "id" | "created_at" | "is_sample" | "is_scheduled" | "version">): Expense {
  const entry: Expense = {
    ...fields,
    id: `local-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`,
    created_at: new Date().toISOString(),
    is_sample: false,
    is_scheduled: isScheduled(fields.date, todayInUae()),
    version: 1,
  };
  write([entry, ...read()]);
  return entry;
}

/** The same rule as the server: `period` narrows the actual totals, and scheduled entries are in none of them. */
function totalsOf(entries: Expense[], period?: Period): ExpenseTotals {
  const total = (treatment: ExpenseTreatment, scheduled: boolean) =>
    sumAmounts(
      entries
        .filter((e) => e.treatment === treatment && e.is_scheduled === scheduled)
        .filter((e) => scheduled || !period || isInPeriod(e.date, period))
        .map((e) => e.amount),
    );
  return {
    actual_operating_total: total("operating", false),
    actual_excluded_inventory_total: total("excluded_inventory", false),
    upcoming_operating_total: total("operating", true),
    upcoming_excluded_inventory_total: total("excluded_inventory", true),
  };
}

const respond = <T>(value: T, ms = 120) =>
  new Promise<T>((resolve) => setTimeout(() => resolve(value), ms));

const noServer = async () => {
  throw new Error("Sample data has no statements.");
};

export const mockApi: FinanceApi = {
  async getCurrencies() {
    const codes = [...new Set([SAMPLE_CURRENCY, ...read().map((e) => e.currency)])];
    return respond({
      current: SAMPLE_CURRENCY,
      saved: codes.map((currency) => ({ currency, reports: 0, expenses: read().filter((e) => e.currency === currency).length })),
    }, 0);
  },
  getAnalytics: async () => null,
  listOrders: async () => null,
  getPayouts: async () => null,
  getReconciliation: async () => null,
  getFees: async () => null,
  getProducts: async () => null,
  confirmPayout: noServer,
  takeBackPayout: noServer,
  saveCost: noServer,
  takeBackCost: noServer,
  joinCodes: noServer,
  getOrder: async () => {
    throw new Error("Sample data has no orders.");
  },
  async getOverview({ from, to, marketplace, currency = SAMPLE_CURRENCY }) {
    if (currency !== SAMPLE_CURRENCY) return null; // the sample reports are in no other
    const channels: Channel[] = marketplace === "all" ? ["amazon_ae", "noon"] : [marketplace];
    let sales = 0n;
    let costs = 0n;
    const points: OverviewPoint[] = eachDay({ from, to }).map((date) => {
      const rows = channels.map((channel) => dailyFils(date, channel));
      const daySales = rows.reduce((total, row) => total + row.sales, 0n);
      const dayCosts = rows.reduce((total, row) => total + row.costs, 0n);
      sales += daySales;
      costs += dayCosts;
      return {
        from: date, to: date, status: "estimated",
        sales: exactly(daySales), marketplace_costs: exactly(dayCosts), contribution: exactly(daySales - dayCosts),
      };
    });

    const contribution = sales - costs;
    const vatCollected = rateOfFils(sales, 500n);
    const vatOnFees = rateOfFils(costs, 500n);
    const held = rateOfFils(sales, 800n);
    const released = rateOfFils(sales, 600n);
    const payout = contribution + vatCollected - vatOnFees - held + released;

    return respond({
      currency: SAMPLE_CURRENCY,
      is_sample: true,
      period: { from, to },
      marketplace,
      statements: points.length,
      latest_statement_on: to,
      lines_without_vat_facts: 0,
      held_rows: 0,
      net_sales_ex_vat: { ...exactly(sales), status: "matched", reasons: [] },
      marketplace_costs: { ...exactly(costs), status: "estimated", reasons: ["vat_estimated"] },
      contribution_after_marketplace_costs: { ...exactly(contribution), status: "estimated", reasons: ["vat_estimated"] },
      expected_payout: { ...exactly(payout), status: "matched", reasons: [] },
      points,
      points_are_months: false,
      payout_bridge: [
        { key: "contribution", ...exactly(contribution) },
        { key: "vat_collected", ...exactly(vatCollected) },
        { key: "vat_on_fees", ...exactly(-vatOnFees) },
        { key: "reserve_held", ...exactly(-held) },
        { key: "reserve_released", ...exactly(released) },
        { key: "adjustments", ...exactly(0n) },
        { key: "payout", ...exactly(payout) },
      ],
    });
  },

  listAdvisorFlags: ({ marketplace }) =>
    respond(
      FLAGS.filter((f) => marketplace === "all" || f.marketplace === "all" || f.marketplace === marketplace),
    ),

  async listExpenses(period, currency = SAMPLE_CURRENCY) {
    const expenses = read().filter((e) => e.currency === currency);
    return respond({ currency, expenses, totals: totalsOf(expenses, period) }, 60);
  },

  // Saving here cannot lose its answer, so the idempotency keys are not needed.
  createExpense: async (input) => respond(newEntry({ ...input, reversal_of: null }), 60),

  async updateExpense(id, input, version) {
    const current = find(id);
    assertNotLocked(current);
    if (current.reversal_of) throw new Error("A reversal cannot be edited. Delete it instead.");
    if (current.version !== version) throw new Error("This entry was changed in another tab. Reload and try again.");
    const updated: Expense = {
      ...current, ...input, is_sample: false, version: version + 1,
      is_scheduled: isScheduled(input.date, todayInUae()),
    };
    write(read().map((e) => (e.id === id ? updated : e)));
    return respond(updated, 60);
  },

  async deleteExpense(id) {
    const entry = find(id);
    assertNotLocked(entry);
    deleted.set(id, entry);
    write(read().filter((e) => e.id !== id));
    return respond(undefined, 60);
  },

  async restoreExpense(id) {
    const entry = deleted.get(id);
    if (!entry) throw new Error("That entry can no longer be restored.");
    if (entry.reversal_of) assertNotLocked(find(entry.reversal_of));
    deleted.delete(id);
    write([entry, ...read()]);
    return respond(entry, 60);
  },

  async reverseExpense(id, date) {
    const original = find(id);
    assertNotLocked(original);
    if (original.reversal_of) throw new Error("A reversal cannot be reversed. Delete it instead.");
    const { amount, vat_amount, description, category, treatment, currency } = original;
    return respond(
      newEntry({
        amount: negate(amount), vat_amount: vat_amount && negate(vat_amount), description, category, treatment, date, currency,
        note: "", reversal_of: id,
      }),
      60,
    );
  },

  async deleteSampleExpenses() {
    const samples = new Set(read().filter((e) => e.is_sample).map((e) => e.id));
    write(read().filter((e) => !samples.has(e.id) && !samples.has(e.reversal_of ?? "")));
    return respond(undefined, 60);
  },
};
