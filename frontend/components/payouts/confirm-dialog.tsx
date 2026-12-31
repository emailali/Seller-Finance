"use client";

import { useId, useState } from "react";
import { useFilters } from "@/components/layout/filters-provider";
import { Money, useCurrency, useInCurrency } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, ApiError } from "@/lib/api";
import { fromFils, parseAmountInput, toFils } from "@/lib/money";
import type { Payout } from "@/lib/types";
import { EXPECTED_FROM } from "./payouts";

interface ConfirmDialogProps {
  payout: Payout;
  onClose: () => void;
  onDone: (text: string) => void;
  /** Somebody else changed the payout, so the page has to load again. */
  onChanged: () => void;
}

export function ConfirmDialog({ payout, onClose, onDone, onChanged }: ConfirmDialogProps) {
  const id = useId();
  const { today } = useFilters();
  const currency = useCurrency()!; // of the payouts on the page
  const named = useInCurrency();
  const [typed, setTyped] = useState("");
  const [day, setDay] = useState(payout.paid_on && payout.paid_on <= today ? payout.paid_on : "");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ field: "amount" | "day" | null; text: string } | null>(null);
  const amount = typed.trim() ? parseAmountInput(typed, { allowZero: true, currency }) : null;
  const difference = amount?.ok ? toFils(amount.value) - toFils(payout.expected) : null;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    const entered = parseAmountInput(typed, { allowZero: true, currency });
    if (!entered.ok) return setProblem({ field: "amount", text: entered.reason.replace(" Use Reverse to cancel an entry.", "") });
    if (!day) return setProblem({ field: "day", text: "Pick the day of the deposit." });
    if (day > today) return setProblem({ field: "day", text: "The day must not be in the future." });
    setBusy(true);
    setProblem(null);
    try {
      const saved = await api.confirmPayout(payout, entered.value, day, currency);
      onDone(saved.state === "differs"
        ? `${payout.payout_ref} is saved with a difference. No other figure changed.`
        : `${payout.payout_ref} is confirmed.`);
    } catch (cause) {
      setProblem({ field: null, text: cause instanceof Error ? cause.message : "Something went wrong." });
      if (cause instanceof ApiError && cause.status === 409) onChanged();
    } finally {
      setBusy(false);
    }
  }
  const describe = (field: "amount" | "day") =>
    problem?.field === field ? { "aria-invalid": true, "aria-describedby": `${id}-problem` } : {};

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="leading-snug break-all">Confirm payout {payout.payout_ref}</DialogTitle>
          <DialogDescription>Enter what your bank statement shows, also if it differs.</DialogDescription>
        </DialogHeader>
        <div className="rounded-lg border bg-subtle/50 px-3 py-2.5 text-sm">
          <p className="flex items-baseline justify-between gap-3"><span>Expected</span> <Money value={payout.expected} className="font-medium" /></p>
          <p className="mt-0.5 text-xs text-muted-foreground">{EXPECTED_FROM[payout.expected_from]}</p>
        </div>
        <form onSubmit={submit} noValidate className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <Label htmlFor={`${id}-amount`} className="mb-1.5">{named("Amount received")}</Label>
              <Input
                id={`${id}-amount`} inputMode="decimal" autoComplete="off" className="num" value={typed} autoFocus
                onChange={(event) => { setTyped(event.target.value); setProblem(null); }} {...describe("amount")}
              />
            </div>
            <div>
              <Label htmlFor={`${id}-day`} className="mb-1.5">Day of the deposit</Label>
              <Input
                id={`${id}-day`} type="date" max={today} className="num" value={day}
                onChange={(event) => { setDay(event.target.value); setProblem(null); }} {...describe("day")}
              />
            </div>
          </div>
          <div aria-live="polite" className="min-h-6 text-sm">
            {difference !== null && (difference === 0n
              ? <StatusBadge status="matched" label="Matches" />
              : (
                <span className="flex flex-wrap items-center gap-2">
                  <StatusBadge status="discrepancy" label="Differs" /> <Money value={fromFils(difference)} />
                </span>
              ))}
          </div>
          {problem && <p id={`${id}-problem`} role="alert" className="text-sm text-status-discrepancy-ink">{problem.text}</p>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={busy} className="hover:bg-primary-hover">{busy ? "Saving…" : "Save"}</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
