"use client";

import { Link2, Trash2, Unlink } from "lucide-react";
import { useId, useState } from "react";
import { useFilters } from "@/components/layout/filters-provider";
import { Money, useCurrency, useInCurrency } from "@/components/shared/money";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, ApiError } from "@/lib/api";
import { parseAmountInput } from "@/lib/money";
import { addDays, formatDate, startOfMonth } from "@/lib/period";
import { MARKETPLACE_LABEL, type Product, type ProductCode } from "@/lib/types";

interface ProductDialogProps {
  product: Product;
  products: Product[];
  canChange: boolean;
  onClose: () => void;
  onChanged: () => void;
}

const nameOf = (code: ProductCode) => `${code.sku} (${MARKETPLACE_LABEL[code.marketplace]}, ${code.account})`;
const keyOf = (code: ProductCode) => `${code.account_id} ${code.sku}`;

export function ProductDialog({ product, products, canChange, onClose, onChanged }: ProductDialogProps) {
  const id = useId();
  const { period, today } = useFilters();
  const currency = useCurrency()!; // of the products on the page
  const named = useInCurrency();
  const { listings, costs } = product;
  const [typed, setTyped] = useState("");
  const [day, setDay] = useState(costs.length > 0 ? today : startOfMonth(period.from));
  const suggested = product.same_code_as;
  const [other, setOther] = useState(suggested ? keyOf(suggested) : "");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const others = products.filter((one) => one !== product).flatMap((one) => one.listings);
  const sameDay = costs.find((cost) => cost.effective_from === day);
  const last = addDays(today, 366);

  async function run(work: () => Promise<unknown>, text: string) {
    if (busy) return;
    setBusy(true);
    setProblem(null);
    setDone("");
    try {
      await work();
      setDone(text);
      setTyped("");
      onChanged();
    } catch (cause) {
      setProblem(cause instanceof Error ? cause.message : "Something went wrong.");
      if (cause instanceof ApiError && cause.status === 409) onChanged();
    } finally {
      setBusy(false);
    }
  }
  function submit(event: React.FormEvent) {
    event.preventDefault();
    const amount = parseAmountInput(typed, { allowZero: true, currency });
    setDone("");
    if (!amount.ok) return setProblem(amount.reason.replace(" Use Reverse to cancel an entry.", ""));
    if (!day || day < "2000-01-01" || day > last) return setProblem("Pick a first day, at most one year from now.");
    void run(() => api.saveCost(listings[0], amount.value, day, sameDay?.id ?? null, currency), "The cost is saved.");
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="leading-snug break-all">Cost of {listings[0].sku}</DialogTitle>
          <DialogDescription>
            What one unit costs you, landed. Leave VAT out if you claim it back.
          </DialogDescription>
        </DialogHeader>
        {canChange && (
          <form onSubmit={submit} noValidate className="space-y-3">
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <Label htmlFor={`${id}-cost`} className="mb-1.5">{named("Unit cost")}</Label>
                <Input
                  id={`${id}-cost`} inputMode="decimal" autoComplete="off" autoFocus className="num" value={typed}
                  onChange={(event) => { setTyped(event.target.value); setProblem(null); }}
                />
              </div>
              <div>
                <Label htmlFor={`${id}-day`} className="mb-1.5">Applies from</Label>
                <Input
                  id={`${id}-day`} type="date" className="num" value={day} min="2000-01-01" max={last}
                  onChange={(event) => { setDay(event.target.value); setProblem(null); }}
                />
              </div>
            </div>
            <p className="text-xs text-muted-foreground">
              {sameDay
                ? <>Replaces <Money value={sameDay.unit_cost} /> from the same day. The old cost stays in the history.</>
                : "It counts for orders from this day until the next cost."}
            </p>
            <Button type="submit" disabled={busy} className="w-full hover:bg-primary-hover">{busy ? "Saving…" : "Save cost"}</Button>
          </form>
        )}
        <div aria-live="polite" className="empty:hidden">
          {done && <p className="text-sm font-medium text-status-complete-ink">{done}</p>}
        </div>
        {problem && <p role="alert" className="text-sm text-status-discrepancy-ink">{problem}</p>}

        <section aria-labelledby={`${id}-history`}>
          <h3 id={`${id}-history`} className="text-sm font-medium">Costs in use</h3>
          {costs.length === 0 ? <p className="mt-1 text-sm text-muted-foreground">None yet.</p> : (
            <ul className="mt-1 divide-y border-y text-sm">
              {costs.map((cost) => (
                <li key={cost.id} className="flex items-center justify-between gap-3 py-1.5">
                  <span>From <span className="num">{formatDate(cost.effective_from)}</span></span>
                  <span className="flex items-center gap-1">
                    <Money value={cost.unit_cost} className="font-medium" />
                    {canChange && (
                      <Button
                        variant="ghost" size="icon-sm" disabled={busy} title="Take back"
                        aria-label={`Take back the cost from ${formatDate(cost.effective_from)}`}
                        onClick={() => void run(() => api.takeBackCost(cost.id), "The cost is taken back.")}
                      >
                        <Trash2 aria-hidden />
                      </Button>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

        {canChange && (listings.length > 1 || others.length > 0) && (
          <section aria-labelledby={`${id}-codes`} className="space-y-2">
            <h3 id={`${id}-codes`} className="text-sm font-medium">One product, several codes</h3>
            {listings.length > 1 && (
              <ul className="divide-y border-y text-sm">
                {listings.map((code) => (
                  <li key={keyOf(code)} className="flex items-center justify-between gap-3 py-1.5">
                    <span className="min-w-0 break-words">{nameOf(code)}</span>
                    <Button
                      variant="ghost" size="icon-sm" disabled={busy} title="Separate" aria-label={`Separate ${nameOf(code)}`}
                      onClick={() => void run(() => api.joinCodes(code, null), `${code.sku} is a product of its own again.`)}
                    >
                      <Unlink aria-hidden />
                    </Button>
                  </li>
                ))}
              </ul>
            )}
            {others.length > 0 && (
              <div className="flex gap-2">
                <Select value={other} onValueChange={setOther}>
                  <SelectTrigger aria-label="Another code of this product" className="min-w-0 flex-1"><SelectValue placeholder="Choose a code" /></SelectTrigger>
                  <SelectContent>
                    {others.map((code) => <SelectItem key={keyOf(code)} value={keyOf(code)}>{nameOf(code)}</SelectItem>)}
                  </SelectContent>
                </Select>
                <Button
                  type="button" variant="outline" disabled={busy || !other}
                  onClick={() => {
                    const code = others.find((one) => keyOf(one) === other);
                    if (code) void run(() => api.joinCodes(code, listings[0]), `${code.sku} now shares these costs.`).then(() => setOther(""));
                  }}
                >
                  <Link2 aria-hidden /> Join
                </Button>
              </div>
            )}
            <p className="text-xs text-muted-foreground">Joined codes share their costs. The same code in two shops is never joined for you.</p>
          </section>
        )}
      </DialogContent>
    </Dialog>
  );
}
