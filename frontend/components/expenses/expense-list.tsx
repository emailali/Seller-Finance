"use client";

import { CalendarClock, MoreHorizontal, PackageX, Pencil, RotateCcw, Search, Trash2 } from "lucide-react";
import { useState } from "react";
import { useFilters } from "@/components/layout/filters-provider";
import { Money } from "@/components/shared/money";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/period";
import { EXPENSE_CATEGORIES, type Expense } from "@/lib/types";
import { cn } from "@/lib/utils";
import type { Notice } from "./expense-calculator-drawer";
import { draftOf, emptyDraft, useExpenses } from "./expense-provider";

interface ExpenseListProps {
  /** Entries for the dates on show. Search and category narrow the list, not the totals. */
  entries: Expense[];
  /** Dated after today. Listed on their own and never part of an actual total. */
  upcoming: Expense[];
  readOnly: boolean;
  onNotice: (notice: Notice | null) => void;
}

const ALL = "all";
const tag = "inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground";

export function ExpenseList({ entries, upcoming, readOnly, onNotice }: ExpenseListProps) {
  const { entries: everything, loadError, reload, draft, setDraft, reverseEntry } = useExpenses();
  const { today } = useFilters();
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<string>(ALL);

  if (loadError)
    return (
      <div className="px-5 py-6 text-sm">
        <p>Entries could not be loaded. {loadError}</p>
        <Button variant="outline" size="sm" className="mt-3" onClick={reload}>Try again</Button>
      </div>
    );
  if (!everything) return <p className="px-5 py-6 text-sm text-muted-foreground">Loading entries…</p>;

  const reversed = new Set(everything.map((e) => e.reversal_of).filter(Boolean));
  const needle = query.trim().toLowerCase();
  const matches = (e: Expense) =>
    (category === ALL || e.category === category) &&
    (!needle || `${e.description} ${e.note} ${e.amount}`.toLowerCase().includes(needle));
  const visibleUpcoming = upcoming
    .filter(matches)
    .sort((a, b) => a.date.localeCompare(b.date) || a.created_at.localeCompare(b.created_at));
  const visible = entries
    .filter(matches)
    .sort((a, b) => b.date.localeCompare(a.date) || b.created_at.localeCompare(a.created_at));
  const samples = everything.filter((e) => e.is_sample).length;

  async function run(action: () => Promise<unknown>, done: Notice) {
    try {
      await action();
      reload();
      onNotice(done);
    } catch (cause) {
      onNotice({ text: cause instanceof Error ? cause.message : "That did not work.", isError: true });
    }
  }

  function edit(entry: Expense) {
    setDraft(draftOf(entry));
    onNotice(null);
  }

  function remove(entry: Expense) {
    const { amount, description, reversal_of } = entry;
    if (draft.editingId === entry.id) setDraft(emptyDraft());
    const restore = () => api.restoreExpense(entry.id);
    void run(() => api.deleteExpense(entry.id), {
      text: <>Deleted {reversal_of && "the reversal of "}{description}, <Money value={amount} />.</>,
      action: { label: "Undo", run: () => void run(restore, { text: `Restored ${description}.` }) },
    });
  }

  function reverse(entry: Expense) {
    if (draft.editingId === entry.id) setDraft(emptyDraft());
    // Cancelling a scheduled entry must not lower today's actuals, so both sides share its date.
    void run(() => reverseEntry(entry.id, entry.is_scheduled ? entry.date : today), {
      text: `Reversed ${entry.description}. An offsetting entry is dated ${entry.is_scheduled ? formatDate(entry.date) : "today"}.`,
    });
  }

  function row(entry: Expense) {
    const isReversed = reversed.has(entry.id);
    const scheduled = entry.is_scheduled;
    const isReversal = entry.reversal_of !== null;
    return (
      <li key={entry.id} className="flex items-start gap-2 py-3">
        <div className="min-w-0 flex-1">
          <p className={cn("text-sm font-medium break-words", isReversed && "text-muted-foreground")}>
            {entry.description}
          </p>
          <p className="text-xs text-muted-foreground">
            <span className="num">{formatDate(entry.date)}</span>, {entry.category}
            {entry.vat_amount !== null && <>, includes VAT <Money value={entry.vat_amount} currency={false} /></>}
          </p>
          {entry.note && <p className="mt-0.5 text-xs break-words text-muted-foreground">{entry.note}</p>}
          {(entry.treatment === "excluded_inventory" || isReversed || isReversal || scheduled || entry.is_sample) && (
            <p className="mt-1.5 flex flex-wrap gap-1">
              {entry.treatment === "excluded_inventory" && (
                <span className={cn(tag, "border-status-estimated/50 text-status-estimated-ink")}>
                  <PackageX className="size-3" aria-hidden /> Excluded: inventory
                </span>
              )}
              {scheduled && (
                <span className={cn(tag, "border-dashed text-foreground")}>
                  <CalendarClock className="size-3" aria-hidden /> Scheduled / Future
                </span>
              )}
              {isReversed && <span className={tag}><RotateCcw className="size-3" aria-hidden /> Reversed</span>}
              {isReversal && <span className={tag}><RotateCcw className="size-3" aria-hidden /> Reversal</span>}
              {entry.is_sample && <span className={tag}>Sample</span>}
            </p>
          )}
        </div>
        <Money value={entry.amount} currency={false} className="pt-0.5 text-sm" />
        {!readOnly && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon-xs" aria-label={`Actions for ${entry.description}, ${formatDate(entry.date)}`}>
                <MoreHorizontal />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {isReversed ? (
                <p className="max-w-52 px-2 py-1.5 text-xs text-muted-foreground">
                  This entry is reversed. Delete its reversal to change it.
                </p>
              ) : (
                <>
                  {!isReversal && (
                    <>
                      <DropdownMenuItem onSelect={() => edit(entry)}><Pencil /> Edit</DropdownMenuItem>
                      <DropdownMenuItem onSelect={() => reverse(entry)}><RotateCcw /> Reverse</DropdownMenuItem>
                    </>
                  )}
                  <DropdownMenuItem variant="destructive" onSelect={() => remove(entry)}><Trash2 /> Delete</DropdownMenuItem>
                </>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </li>
    );
  }

  return (
    <div className="px-5 pt-2 pb-5">
      <div className="flex gap-2">
        <div className="relative flex-1">
          <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input
            type="search" aria-label="Search entries" placeholder="Search entries" className="h-8 pl-8"
            value={query} onChange={(event) => setQuery(event.target.value)}
          />
        </div>
        <Select value={category} onValueChange={setCategory}>
          <SelectTrigger size="sm" aria-label="Filter by category" className="w-40"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All categories</SelectItem>
            {EXPENSE_CATEGORIES.map((name) => <SelectItem key={name} value={name}>{name}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>

      {visible.length < entries.length && (
        <p className="mt-2 text-xs text-muted-foreground">
          Showing <span className="num">{visible.length}</span> of <span className="num">{entries.length}</span>.
          Totals below cover all <span className="num">{entries.length}</span>.
        </p>
      )}

      {visible.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">
          {entries.length === 0 ? "No expenses on these dates yet." : "No entries match on these dates."}
        </p>
      ) : (
        <ul className="mt-2 divide-y">
          {visible.map(row)}
        </ul>
      )}

      {visibleUpcoming.length > 0 && (
        <section aria-labelledby="upcoming-title" className="mt-2 border-t pt-4">
          <h4 id="upcoming-title" className="text-sm font-semibold">Upcoming</h4>
          <p className="text-xs text-muted-foreground">Each one counts from its own date.</p>
          <ul className="mt-1 divide-y">{visibleUpcoming.map(row)}</ul>
        </section>
      )}

      {samples > 0 && (
        <p className="mt-2 flex items-center justify-between gap-2 border-t pt-3 text-xs text-muted-foreground">
          <span><span className="num">{samples}</span> sample entries are included, some on other dates.</span>
          <Button
            variant="outline" size="xs"
            onClick={() => {
              if (everything.some((e) => e.is_sample && e.id === draft.editingId)) setDraft(emptyDraft());
              void run(() => api.deleteSampleExpenses(), { text: "Sample entries removed." });
            }}
          >
            Remove samples
          </Button>
        </p>
      )}
    </div>
  );
}
