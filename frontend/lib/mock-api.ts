import type { FinanceApi } from "./api";
import { checkExpenses } from "./contract";
import { fromFils, negate, rateOfFils, sumAmounts } from "./money";
import { addDays, eachDay, isInPeriod, isScheduled, startOfMonth, todayInUae, type Period } from "./period";
import type { AdvisorFlag, Expense, ExpenseTotals, ExpenseTreatment, Marketplace, SeriesPoint } from "./types";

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
    id: "flag-cogs", kind: "missing_cogs", marketplace: "all", status: "incomplete",
    title: "14 SKUs have no product cost",
    detail: "Profit after COGS stays hidden until these costs are added.",
    action_label: "Add costs", action_href: "/products",
  },
  {
    id: "flag-payout", kind: "unconfirmed_payout", marketplace: "amazon_ae", status: "estimated",
    title: "2 Amazon.ae payouts not confirmed in your bank",
    detail: "The statement shows them as sent. No matching deposit is recorded yet.",
    action_label: "Review payouts", action_href: "/payouts",
  },
  {
    id: "flag-quarantine", kind: "quarantined_lines", marketplace: "noon", status: "discrepancy",
    title: "7 Noon statement lines quarantined",
    detail: "Their fee types were not recognised, so they are left out of every total.",
    action_label: "Inspect lines", action_href: "/advisor",
  },
];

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
    is_scheduled: isScheduled(date, today), version: 1,
  }));
}

/** Entries saved by an older version of this app have no VAT amount or version. */
function complete(entries: Expense[]): Expense[] {
  const today = todayInUae();
  return entries.map((entry) => ({
    ...entry,
    vat_amount: entry.vat_amount ?? null,
    version: entry.version ?? 1,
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

export const mockApi: FinanceApi = {
  getAnalytics: async () => null,
  listOrders: async () => null,
  getOrder: async () => {
    throw new Error("Sample data has no orders.");
  },
  async getOverview({ from, to, marketplace }) {
    const channels: Channel[] = marketplace === "all" ? ["amazon_ae", "noon"] : [marketplace];
    let sales = 0n;
    let costs = 0n;
    const series: SeriesPoint[] = eachDay({ from, to }).map((date) => {
      const rows = channels.map((channel) => dailyFils(date, channel));
      const daySales = rows.reduce((total, row) => total + row.sales, 0n);
      const dayCosts = rows.reduce((total, row) => total + row.costs, 0n);
      sales += daySales;
      costs += dayCosts;
      return {
        date,
        sales: fromFils(daySales),
        marketplace_costs: fromFils(dayCosts),
        contribution: fromFils(daySales - dayCosts),
      };
    });

    const contribution = sales - costs;
    const vatCollected = rateOfFils(sales, 500n);
    const vatOnFees = rateOfFils(costs, 500n);
    const held = rateOfFils(sales, 800n);
    const released = rateOfFils(sales, 600n);
    const payout = contribution + vatCollected - vatOnFees - held + released;

    return respond({
      is_sample: true,
      period: { from, to },
      marketplace,
      net_sales_ex_vat: {
        amount: fromFils(sales), status: "matched",
        status_note: "Every order line found on a marketplace statement",
      },
      contribution_after_marketplace_costs: {
        amount: fromFils(contribution), status: "estimated",
        status_note: "Some fulfilment fees are not final yet",
      },
      expected_payout: {
        amount: fromFils(payout), status: "estimated",
        status_note: "Changes when reserves are released",
      },
      series,
      profit_to_payout_bridge: [
        { key: "contribution", label: "Contribution after marketplace costs", amount: fromFils(contribution), kind: "start" },
        { key: "vat_collected", label: "VAT collected on sales", amount: fromFils(vatCollected), kind: "adjustment" },
        { key: "vat_on_fees", label: "VAT charged on marketplace fees", amount: fromFils(-vatOnFees), kind: "adjustment" },
        { key: "reserve_held", label: "Reserve held by marketplace", amount: fromFils(-held), kind: "adjustment" },
        { key: "reserve_released", label: "Earlier reserve released", amount: fromFils(released), kind: "adjustment" },
        { key: "payout", label: "Expected payout", amount: fromFils(payout), kind: "total" },
      ],
    });
  },

  listAdvisorFlags: (marketplace) =>
    respond(
      FLAGS.filter((f) => marketplace === "all" || f.marketplace === "all" || f.marketplace === marketplace),
    ),

  async listExpenses(period) {
    const expenses = read();
    return respond({ expenses, totals: totalsOf(expenses, period) }, 60);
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
    const { amount, vat_amount, description, category, treatment } = original;
    return respond(
      newEntry({
        amount: negate(amount), vat_amount: vat_amount && negate(vat_amount), description, category, treatment, date,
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
