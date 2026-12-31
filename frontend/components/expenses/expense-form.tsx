"use client";

import { AnimatePresence, motion } from "framer-motion";
import { ChevronDown, TriangleAlert } from "lucide-react";
import { useId, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { useFilters } from "@/components/layout/filters-provider";
import { CurrencySelect } from "@/components/shared/currency-select";
import { InCurrency, Money } from "@/components/shared/money";
import { Segmented } from "@/components/shared/segmented";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import { followWording, looksLikeInventory } from "@/lib/inventory";
import { parseAmountInput, toFils } from "@/lib/money";
import { formatDate, isInPeriod, isScheduled } from "@/lib/period";
import { EXPENSE_CATEGORIES, type ExpenseCategory, type ExpenseInput } from "@/lib/types";
import { cn } from "@/lib/utils";
import type { Notice } from "./expense-calculator-drawer";
import { draftOf, emptyDraft, useExpenses, type ExpenseDraft } from "./expense-provider";

type Errors = Partial<Record<"amount" | "currency" | "description" | "date" | "vatAmount", string>>;

export function ExpenseForm({ onNotice }: { onNotice: (notice: Notice | null) => void }) {
  const { draft, setDraft, reload, scope, setScope } = useExpenses();
  const { period, today, currency: shown, showCurrency } = useFilters();
  const currency = draft.currency ?? shown;
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [errors, setErrors] = useState<Errors>({});
  const [saving, setSaving] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const id = useId();

  const scheduled = isScheduled(draft.date, today);
  const editing = draft.editingId !== null;
  const showDetails = detailsOpen || editing;
  // Also for a saved exclusion without the wording, so it can be seen and changed.
  const inventory =
    draft.treatment === "excluded_inventory" || looksLikeInventory(draft.description, draft.note);

  function change(patch: Partial<ExpenseDraft>) {
    setDraft((current) => {
      const next = { ...current, ...patch };
      const { treatment, chosen } = followWording(
        { treatment: next.treatment, chosen: next.treatmentChosen },
        looksLikeInventory(current.description, current.note),
        looksLikeInventory(next.description, next.note),
      );
      return { ...next, treatment, treatmentChosen: chosen };
    });
    setErrors((current) => {
      const next = { ...current };
      for (const key of Object.keys(patch)) delete next[key as keyof Errors];
      return next;
    });
  }

  const focusField = (name: string) =>
    form.current?.querySelector<HTMLElement>(`[name="${name}"]`)?.focus();

  /** After a conflict: puts the saved entry in the form, instead of what was typed. */
  async function loadLatest(id: string) {
    try {
      const latest = (await api.listExpenses()).expenses.find((entry) => entry.id === id);
      setDraft(latest ? draftOf(latest) : emptyDraft());
      setErrors({});
      onNotice(latest ? null : { text: "This entry has been deleted.", isError: true });
    } catch (cause) {
      onNotice({ text: cause instanceof Error ? cause.message : "Could not load it.", isError: true });
    }
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (saving) return;
    const amount = parseAmountInput(draft.amount, { currency });
    const vat = draft.vatAmount.trim() ? parseAmountInput(draft.vatAmount, { allowZero: true, currency }) : null;
    const description = draft.description.trim();
    const problems: Errors = {};
    if (!amount.ok) problems.amount = amount.reason;
    if (!currency) problems.currency = "Choose a currency.";
    if (!description) problems.description = "Say what it was for.";
    if (!draft.date) problems.date = "Pick a date.";
    if (vat && !vat.ok) problems.vatAmount = vat.reason;
    if (amount.ok && vat?.ok && toFils(vat.value) > toFils(amount.value))
      problems.vatAmount = "VAT cannot be more than the amount.";
    setErrors(problems);
    if (!amount.ok || !currency || (vat && !vat.ok) || Object.keys(problems).length > 0) {
      const first = (["amount", "currency", "description", "date", "vatAmount"] as const).find((name) => problems[name]);
      // The field has to be on screen before it can take the focus.
      if (first === "date" || first === "vatAmount") flushSync(() => setDetailsOpen(true));
      if (first) focusField(first);
      return;
    }

    const input: ExpenseInput = {
      amount: amount.value,
      vat_amount: vat?.value ?? null,
      description,
      date: draft.date,
      category: draft.category,
      note: draft.note.trim(),
      treatment: draft.treatment,
      currency,
    };
    setSaving(true);
    try {
      if (draft.editingId) await api.updateExpense(draft.editingId, input, draft.version);
      else await api.createExpense(input, draft.key);
      reload();
      const elsewhere = currency !== shown;
      // The list shows one currency at a time, so it follows the entry.
      if (elsewhere) showCurrency(currency);
      setDraft(emptyDraft());
      setDetailsOpen(false);
      focusField("amount");
      const verb = editing ? "Updated" : "Added";
      const hidden = !scheduled && scope === "period" && !isInPeriod(input.date, period);
      onNotice({
        text: (
          <>
            {verb} {input.description}, <InCurrency code={currency}><Money value={input.amount} /></InCurrency>.
            {elsewhere && ` Every page now shows ${currency}.`}
            {hidden && ` It is dated ${formatDate(input.date)}, outside the selected dates.`}
            {scheduled && ` Scheduled: it counts from ${formatDate(input.date)}.`}
          </>
        ),
        action: hidden ? { label: "Show all dates", run: () => setScope("all") } : undefined,
      });
    } catch (cause) {
      const text = cause instanceof Error ? cause.message : "Could not save.";
      const conflict = cause instanceof ApiError && cause.status === 409;
      if (conflict) reload();
      if (conflict && draft.editingId) {
        const id = draft.editingId;
        onNotice({ text, isError: true, action: { label: "Load the saved entry", run: () => void loadLatest(id) } });
      } else {
        // The key belongs to an entry that is already saved, so adding this one now needs a key of its own.
        if (conflict) setDraft((current) => ({ ...current, key: crypto.randomUUID() }));
        onNotice({ text, isError: true });
      }
    } finally {
      setSaving(false);
    }
  }

  const describe = (key: keyof Errors) =>
    errors[key] ? { "aria-invalid": true, "aria-describedby": `${id}-${key}-error` } : {};
  const errorText = (key: keyof Errors) =>
    errors[key] && (
      <p id={`${id}-${key}-error`} className="mt-1 text-xs text-status-discrepancy-ink">
        {errors[key]}
      </p>
    );

  return (
    <form ref={form} onSubmit={submit} noValidate className="space-y-4 px-5 py-4" aria-label={editing ? "Edit expense" : "Add expense"}>
      {editing && <p className="text-sm font-semibold">Editing entry</p>}
      <div>
        <div className="grid grid-cols-[minmax(0,1fr)_7.5rem] gap-3">
          <div>
            <Label htmlFor={`${id}-amount`} className="mb-1.5">Amount{currency && ` (${currency})`}</Label>
            <Input
              id={`${id}-amount`} name="amount" inputMode="decimal" autoComplete="off" autoFocus
              placeholder="0.00" value={draft.amount} {...describe("amount")}
              onChange={(event) => change({ amount: event.target.value })}
              className="num h-11 text-lg md:text-lg"
            />
          </div>
          <div>
            <Label htmlFor={`${id}-currency`} className="mb-1.5">Currency</Label>
            <CurrencySelect
              id={`${id}-currency`} name="currency" value={currency ?? ""} {...describe("currency")}
              onValueChange={(code) => change({ currency: code })} className="h-11"
            />
          </div>
        </div>
        {errorText("amount")}
        {errorText("currency")}
      </div>

      <div>
        <Label htmlFor={`${id}-description`} className="mb-1.5">What was it for?</Label>
        <Input
          id={`${id}-description`} name="description" autoComplete="off" maxLength={200}
          placeholder="Office rent" value={draft.description} {...describe("description")}
          onChange={(event) => change({ description: event.target.value })}
        />
        {errorText("description")}
      </div>

      <div aria-live="polite">
        <AnimatePresence initial={false}>
          {inventory && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.18 }}
              className="overflow-hidden"
            >
              <div className="space-y-3 rounded-lg border border-status-estimated/50 bg-status-estimated/10 p-3">
                <p className="flex gap-2 text-sm">
                  <TriangleAlert className="mt-0.5 size-4 shrink-0 text-status-estimated" aria-hidden />
                  <span>
                    <strong className="font-semibold text-status-estimated-ink">Check this entry. </strong>
                    Is this an inventory purchase or an operating expense? Inventory purchases are
                    excluded from operating expenses by default to avoid double-counting COGS.
                  </span>
                </p>
                <Segmented
                  label="How to count this entry"
                  value={draft.treatment}
                  onValueChange={(treatment) => change({ treatment, treatmentChosen: true })}
                  options={[
                    { value: "excluded_inventory", label: "Inventory: exclude" },
                    { value: "operating", label: "Expense: include" },
                  ]}
                  className="w-full"
                />
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
      {!inventory && (
        <button
          type="button"
          onClick={() => change({ treatment: "excluded_inventory", treatmentChosen: true })}
          className="block min-h-6 text-left text-xs text-muted-foreground underline underline-offset-4 hover:text-foreground"
        >
          This is stock I will sell
        </button>
      )}

      {!editing && (
        <button
          type="button"
          aria-expanded={showDetails}
          aria-controls={`${id}-details`}
          onClick={() => setDetailsOpen((open) => !open)}
          className="flex min-h-6 w-full items-center gap-1.5 rounded-md text-left text-xs text-muted-foreground hover:text-foreground"
        >
          <ChevronDown className={cn("size-4 transition-transform", !showDetails && "-rotate-90")} aria-hidden />
          <span className="font-medium">Date, category, VAT and note</span>
          {!showDetails && (
            <span className="ml-auto truncate">
              <span className="num">{draft.date ? formatDate(draft.date) : "No date"}</span>, {draft.category}
            </span>
          )}
        </button>
      )}

      <div id={`${id}-details`} hidden={!showDetails} className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <Label htmlFor={`${id}-date`} className="mb-1.5">Date</Label>
            <Input
              id={`${id}-date`} name="date" type="date" value={draft.date} {...describe("date")}
              onChange={(event) => change({ date: event.target.value })}
              className="num"
            />
            {errorText("date")}
            {scheduled && (
              <p className="mt-1 text-xs text-muted-foreground">
                Scheduled: left out of totals until this date.
              </p>
            )}
          </div>
          <div className="min-w-0">
            <Label htmlFor={`${id}-category`} className="mb-1.5">Category</Label>
            <Select value={draft.category} onValueChange={(category) => change({ category: category as ExpenseCategory })}>
              <SelectTrigger id={`${id}-category`} className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                {EXPENSE_CATEGORIES.map((category) => (
                  <SelectItem key={category} value={category}>{category}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
        <div>
          <Label htmlFor={`${id}-vat`} className="mb-1.5">VAT included{currency && ` (${currency})`}, optional</Label>
          <Input
            id={`${id}-vat`} name="vatAmount" inputMode="decimal" autoComplete="off"
            value={draft.vatAmount} {...describe("vatAmount")}
            onChange={(event) => change({ vatAmount: event.target.value })}
            className="num"
          />
          {errorText("vatAmount")}
          <p className="mt-1 text-xs text-muted-foreground">
            Copy it from the invoice. Leave it empty if you do not know it. It is never worked out for you.
          </p>
        </div>
        <div>
          <Label htmlFor={`${id}-note`} className="mb-1.5">Note</Label>
          <Textarea
            id={`${id}-note`} name="note" rows={2} maxLength={500} value={draft.note}
            onChange={(event) => change({ note: event.target.value })}
            className="min-h-14"
          />
        </div>
      </div>

      <div className="flex gap-2">
        <TactileButton type="submit" aria-disabled={saving} className="flex-1 hover:bg-primary-hover">
          {editing ? "Save changes" : "Add expense"}
        </TactileButton>
        {editing && (
          <Button
            type="button" variant="outline"
            onClick={() => {
              setDraft(emptyDraft());
              setErrors({});
              focusField("amount");
            }}
          >
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}
