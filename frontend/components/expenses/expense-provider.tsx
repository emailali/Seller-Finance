"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useFilters } from "@/components/layout/filters-provider";
import { useSession } from "@/components/session/session-provider";
import { useAsync } from "@/hooks/use-async";
import { api, ApiError } from "@/lib/api";
import { todayInUae } from "@/lib/period";
import type { CurrencyCode, Expense, ExpenseCategory, ExpenseTotals, ExpenseTreatment } from "@/lib/types";

/** Which dates the drawer shows. */
export type Scope = "period" | "all";

/** What the form holds. Amount stays exactly as typed until it is submitted. */
export interface ExpenseDraft {
  editingId: string | null;
  /** The version being edited. */
  version: number;
  /** Idempotency key of a new entry. It stays the same until the entry is saved, so a retry never adds a second one. */
  key: string;
  amount: string;
  /** Null for the one that the pages show. */
  currency: CurrencyCode | null;
  /** Empty means not known. */
  vatAmount: string;
  description: string;
  date: string;
  category: ExpenseCategory;
  note: string;
  treatment: ExpenseTreatment;
  /** True once a person picked the treatment, or it came from a saved entry. */
  treatmentChosen: boolean;
}

export function emptyDraft(): ExpenseDraft {
  return {
    editingId: null, version: 0, key: crypto.randomUUID(), amount: "", currency: null, vatAmount: "", description: "", date: todayInUae(),
    category: "Other", note: "", treatment: "operating", treatmentChosen: false,
  };
}

export function draftOf(entry: Expense): ExpenseDraft {
  return {
    ...emptyDraft(),
    editingId: entry.id, version: entry.version, amount: entry.amount, currency: entry.currency, vatAmount: entry.vat_amount ?? "",
    description: entry.description, date: entry.date, category: entry.category, note: entry.note,
    treatment: entry.treatment, treatmentChosen: true,
  };
}

interface ExpenseContextValue {
  drawerOpen: boolean;
  openDrawer: () => void;
  closeDrawer: () => void;
  draft: ExpenseDraft;
  setDraft: React.Dispatch<React.SetStateAction<ExpenseDraft>>;
  /** Of the entries and totals below. Null until they are known. */
  currency: CurrencyCode | null;
  /** Null until the first load finishes. */
  entries: Expense[] | null;
  scope: Scope;
  setScope: (scope: Scope) => void;
  /** From the server, for the selected dates. Null until they are known for exactly those dates. */
  periodTotals: ExpenseTotals | null;
  /** The same over all dates. Loaded only while `scope` asks for it. */
  allTotals: ExpenseTotals | null;
  /** Reverses an entry. A retry sends the same key and date again. */
  reverseEntry: (id: string, date: string) => Promise<Expense>;
  loadError: string | null;
  reload: () => void;
}

const ExpenseContext = createContext<ExpenseContextValue | null>(null);

/** Sits above the pages, so a half-typed entry survives closing the drawer. */
export function ExpenseProvider({ children }: { children: React.ReactNode }) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [scope, setScope] = useState<Scope>("period");
  const { today, period: { from, to }, asked } = useFilters();
  const session = useSession();
  const [draft, setDraft] = useState(() => session?.drafts.get(session.workspace) ?? emptyDraft());
  useEffect(() => {
    session?.drafts.set(session.workspace, draft);
  }, [session, draft]);

  const load = useCallback(async () => {
    const [selected, all] = await Promise.all([
      api.listExpenses({ from, to }, asked),
      scope === "all" ? api.listExpenses(undefined, asked) : null,
    ]);
    return { from, to, today, asked, currency: selected.currency, entries: selected.expenses, period: selected.totals, all: all?.totals ?? null };
  }, [from, to, today, scope, asked]);
  const { data, error: loadError, retry: reload } = useAsync(load);
  // Earlier data stays on screen while new data loads, but a total must never stand under other dates or another currency.
  const current = data && data.from === from && data.to === to && data.today === today && data.asked === asked ? data : null;

  const reversals = useRef(new Map<string, { date: string; key: string }>());
  const reverseEntry = useCallback(async (id: string, date: string) => {
    const attempt = reversals.current.get(id) ?? { date, key: crypto.randomUUID() };
    reversals.current.set(id, attempt);
    try {
      const reversal = await api.reverseExpense(id, attempt.date, attempt.key);
      reversals.current.delete(id);
      return reversal;
    } catch (cause) {
      // Keep the key only while it is unknown whether the server saved the reversal.
      if (cause instanceof ApiError && cause.status >= 400 && cause.status < 500) reversals.current.delete(id);
      throw cause;
    }
  }, []);

  const value = useMemo<ExpenseContextValue>(
    () => ({
      drawerOpen,
      openDrawer: () => setDrawerOpen(true),
      closeDrawer: () => {
        setDrawerOpen(false);
        setScope("period");
      },
      draft, setDraft, scope, setScope, loadError, reload, reverseEntry,
      currency: data?.currency ?? null,
      entries: data?.entries ?? null,
      periodTotals: current?.period ?? null,
      allTotals: current?.all ?? null,
    }),
    [drawerOpen, draft, scope, loadError, reload, reverseEntry, data, current],
  );
  return <ExpenseContext value={value}>{children}</ExpenseContext>;
}

export function useExpenses() {
  const context = useContext(ExpenseContext);
  if (!context) throw new Error("useExpenses needs an ExpenseProvider above it.");
  return context;
}
