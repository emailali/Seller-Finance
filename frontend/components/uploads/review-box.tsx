"use client";

import { TriangleAlert } from "lucide-react";
import { useId, useRef, useState } from "react";
import { Card } from "@/components/shared/card";
import { Money, useCurrency, useInCurrency } from "@/components/shared/money";
import { Segmented } from "@/components/shared/segmented";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { CLASSIFICATION_LABEL } from "@/lib/analytics";
import { CLASSIFICATIONS } from "@/lib/codes";
import { isNegative, negate, parseAmountInput, toFils } from "@/lib/money";
import type { Classification, HeldRow } from "@/lib/types";
import { formatCount, HELD_LABEL, rowsText } from "@/lib/uploads";
import type { FileName } from "./reading-report";

const FIRST = 10;

export interface ReviewRow extends Pick<
  HeldRow, "file_id" | "sheet_number" | "row_number" | "reason" | "detail" | "label" | "amount" | "action"
> {
  key: string;
}
export interface Said {
  classification: Classification;
  /** Null keeps the amount of the file. */
  amount: string | null;
}

interface ReviewBoxProps {
  rows: ReviewRow[];
  /** All that wait. `rows` can be only the first of them. */
  held: number;
  converted: number;
  fileName: FileName;
  canEdit: boolean;
  /** What was chosen and is not saved yet. Only in a preview. */
  said?: ReadonlyMap<string, Said>;
  onSay: (keys: string[], said: Said) => void | Promise<void>;
  onUndo?: (key: string) => void;
  /** Goes to where files are chosen. */
  onUpload?: () => void;
  busy?: boolean;
  error?: { key: string; text: string } | null;
}

/** The rows with the same label that wait for the same reason. */
const alike = (rows: ReviewRow[], row: ReviewRow) => row.action !== "classify" || row.label === null ? [] : rows.filter((other) =>
  other.key !== row.key && other.action === "classify" && other.reason === row.reason && other.label === row.label);

/** Directly below the held rows: why each one waits, and what the person can do about it. */
export function ReviewBox({ rows, held, converted, fileName, canEdit, said, onSay, onUndo, onUpload, busy = false, error }: ReviewBoxProps) {
  const id = useId();
  const title = useRef<HTMLHeadingElement>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  if (held === 0) return null;
  const shown = all ? rows : rows.slice(0, FIRST);
  const left = rows.filter((row) => !said?.has(row.key));

  async function say(keys: string[], what: Said) {
    if (busy) return;
    await onSay(keys, what);
    setOpen(null);
    title.current?.focus(); // the button that had it is gone
  }

  return (
    <Card aria-labelledby={id} className="min-w-0 border-status-estimated/50">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id={id} ref={title} tabIndex={-1} className="font-semibold outline-none">Review the held rows</h3>
        <p className="num flex flex-wrap gap-2 text-sm">
          <StatusBadge status="estimated" label={`${formatCount(held)} held`} />
          <StatusBadge status="complete" label={`${formatCount(converted)} converted`} />
        </p>
      </div>
      <div className="mt-3 flex gap-2.5 rounded-lg border border-status-estimated/40 bg-status-estimated/10 px-4 py-3 text-sm">
        <TriangleAlert className="mt-0.5 size-4 shrink-0 text-status-estimated" aria-hidden />
        <div>
          <h4 className="font-semibold">Do this first</h4>
          <p className="mt-0.5 max-w-prose">
            Essential for us and for you — fix or confirm these items first so your audit totals, fee-reversal checks, and
            dispute windows aren&apos;t skewed.
          </p>
        </div>
      </div>
      <ul aria-label="Rows to review" className="mt-2 divide-y pointer-coarse:[&_button]:min-h-11">
        {shown.map((row) => {
          const chosen = said?.get(row.key);
          return (
            <li key={row.key} className="py-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="num font-medium">Row {row.row_number}</span>
                <StatusBadge status="estimated" label={HELD_LABEL[row.reason]} />
                <span className="num text-xs wrap-anywhere text-muted-foreground">
                  {fileName(row.file_id)}{row.sheet_number > 1 && `, sheet ${row.sheet_number}`}
                </span>
              </div>
              <p className="mt-1 max-w-prose">{row.detail}</p>
              {chosen ? (
                <div className="mt-1.5 flex flex-wrap items-center gap-2">
                  <StatusBadge status="complete" label="Your choice" />
                  <span>
                    {CLASSIFICATION_LABEL[chosen.classification]}{chosen.amount !== null && <>, <Money value={chosen.amount} /></>}
                  </span>
                  <Button variant="ghost" size="sm" disabled={busy} aria-label={`Undo the choice for row ${row.row_number}`} onClick={() => onUndo?.(row.key)}>
                    Undo
                  </Button>
                </div>
              ) : canEdit && open !== row.key && (
                <div className="mt-2 flex flex-wrap gap-2">
                  {row.action === "classify" && (
                    <Button
                      variant="outline" size="sm" disabled={busy} aria-label={`Accept row ${row.row_number} as-is`}
                      onClick={() => void say([row.key], { classification: "unmapped", amount: null })}
                    >
                      Accept as-is
                    </Button>
                  )}
                  {(row.action === "classify" || row.action === "adjust") && (
                    <Button variant="outline" size="sm" disabled={busy} aria-label={`Edit value or type of row ${row.row_number}`} onClick={() => setOpen(row.key)}>
                      Edit value or type
                    </Button>
                  )}
                  {row.action === "upload_again" && onUpload && (
                    <Button variant="outline" size="sm" className="h-auto min-h-8 whitespace-normal" disabled={busy} onClick={onUpload}>
                      Upload matching orders/VAT export
                    </Button>
                  )}
                  {row.action !== "unknown" && (
                    <Button
                      variant="ghost" size="sm" disabled={busy} aria-label={`Skip row ${row.row_number}`}
                      onClick={() => void say([row.key], { classification: "left_out", amount: null })}
                    >
                      Skip row
                    </Button>
                  )}
                </div>
              )}
              {open === row.key && canEdit && !chosen && (
                <EditForm row={row} same={alike(left, row)} busy={busy} onSay={say} onCancel={() => setOpen(null)} />
              )}
              {error?.key === row.key && <p role="alert" className="mt-2 text-status-discrepancy-ink">{error.text}</p>}
            </li>
          );
        })}
      </ul>
      {rows.length > shown.length && (
        <Button variant="ghost" size="sm" onClick={() => setAll(true)}>Show {formatCount(rows.length)} rows</Button>
      )}
      {held > rows.length && (
        <p className="text-xs text-muted-foreground">
          These are the first {formatCount(rows.length)} of {formatCount(held)}. {said ? "You can review the others once this is saved." : "The others follow once these are decided."}
        </p>
      )}
    </Card>
  );
}

interface EditFormProps {
  row: ReviewRow;
  same: ReviewRow[];
  busy: boolean;
  onSay: (keys: string[], said: Said) => void;
  onCancel: () => void;
}

function EditForm({ row, same, busy, onSay, onCancel }: EditFormProps) {
  const currency = useCurrency();
  const named = useInCurrency();
  const id = useId();
  const mustType = row.amount === null || row.action === "adjust";
  const [what, setWhat] = useState<Classification | "">("");
  const [direction, setDirection] = useState<"in" | "out">(row.amount !== null && isNegative(row.amount) ? "out" : "in");
  const [typed, setTyped] = useState(mustType || row.amount === null ? "" : isNegative(row.amount) ? negate(row.amount) : row.amount);
  const [withSame, setWithSame] = useState(false);
  const [problem, setProblem] = useState<{ of: "what" | "amount"; text: string } | null>(null);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!what) return setProblem({ of: "what", text: "Choose what this row is." });
    if (typed.trim().startsWith("-")) return setProblem({ of: "amount", text: "Enter the amount without a minus, and choose its effect above." });
    const amount = parseAmountInput(typed, { currency });
    if (!amount.ok) return setProblem({ of: "amount", text: amount.reason });
    const value = direction === "in" ? amount.value : negate(amount.value);
    const isRead = !mustType && row.amount !== null && toFils(value) === toFils(row.amount);
    if (withSame && !isRead) return setProblem({ of: "amount", text: "A changed value is for one row only. Clear the box about the other rows." });
    onSay([row.key, ...(withSame ? same.map((other) => other.key) : [])], { classification: what, amount: isRead ? null : value });
  }

  return (
    <form
      onSubmit={submit} noValidate aria-label={`Edit row ${row.row_number}`}
      className="mt-2 space-y-3 rounded-lg border bg-subtle/50 p-4"
    >
      <div>
        <Label htmlFor={`${id}-what`} className="mb-1.5">What this row is</Label>
        <Select value={what} onValueChange={(value) => {
          setWhat(value as Classification);
          setProblem(null);
        }}>
          <SelectTrigger
            id={`${id}-what`} autoFocus className="w-full sm:w-80"
            {...(problem?.of === "what" && { "aria-invalid": true, "aria-describedby": `${id}-problem` })}
          >
            <SelectValue placeholder="Choose one" />
          </SelectTrigger>
          <SelectContent>
            {CLASSIFICATIONS.filter((name) => name !== "left_out").map((name) => (
              <SelectItem key={name} value={name}>{CLASSIFICATION_LABEL[name]}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <Segmented
        label="Effect on the payout" value={direction} onValueChange={setDirection}
        options={[{ value: "in", label: "Raises the payout" }, { value: "out", label: "Lowers the payout" }]}
      />
      <div>
        <Label htmlFor={`${id}-amount`} className="mb-1.5">{named("Amount")}</Label>
        <Input
          id={`${id}-amount`} inputMode="decimal" autoComplete="off" placeholder="0.00" value={typed} className="num sm:w-48"
          onChange={(event) => {
            setTyped(event.target.value);
            setProblem(null);
          }}
          {...(problem?.of === "amount" && { "aria-invalid": true, "aria-describedby": `${id}-problem` })}
        />
        <p className="mt-1 max-w-prose text-xs text-muted-foreground">
          {mustType && `No amount${currency ? ` in ${currency}` : ""} could be read from this row. `}
          A value that you type is saved as a manual adjustment and marked as typed. It never makes a check against the
          report&apos;s total pass.
        </p>
      </div>
      {same.length > 0 && (
        <label className="flex items-start gap-2.5 text-sm">
          <input
            type="checkbox" checked={withSame} onChange={(event) => setWithSame(event.target.checked)}
            className="mt-0.5 size-4 accent-primary"
          />
          Also the {same.length === 1 ? "other row" : `other ${rowsText(same.length)}`} with this label
        </label>
      )}
      {problem && <p id={`${id}-problem`} role="alert" className="text-sm text-status-discrepancy-ink">{problem.text}</p>}
      <div className="flex gap-2">
        <Button type="submit" size="sm" className="hover:bg-primary-hover" aria-disabled={busy}>{busy ? "Saving…" : "Use this"}</Button>
        <Button type="button" variant="ghost" size="sm" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}
