"use client";

import { PencilLine, RotateCcw } from "lucide-react";
import { useCallback, useId, useRef, useState } from "react";
import { Card } from "@/components/shared/card";
import { Money } from "@/components/shared/money";
import { Segmented } from "@/components/shared/segmented";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAsync } from "@/hooks/use-async";
import type { UploadsApi } from "@/lib/api";
import { CLASSIFICATION_LABEL } from "@/lib/analytics";
import { negate, parseAmountInput } from "@/lib/money";
import type { Classification, HeldRows, HeldRowState } from "@/lib/types";
import { formatCount, rowsText } from "@/lib/uploads";
import type { FileName } from "./reading-report";

const FIRST = 20;

interface HeldRowsCardProps {
  uploadId: string;
  client: UploadsApi;
  canEdit: boolean;
  fileName: FileName;
}

const messageOf = (cause: unknown) => (cause instanceof Error ? cause.message : "Something went wrong.");

/** The held rows of a saved upload as they are now, and the place to say what they are. */
export function HeldRowsCard({ uploadId, client, canEdit, fileName }: HeldRowsCardProps) {
  const load = useCallback(() => client.heldRows(uploadId), [client, uploadId]);
  const { data: loaded, error: loadError, retry } = useAsync(load);
  const [changed, setChanged] = useState<HeldRows | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ row: string; text: string } | null>(null);
  const [done, setDone] = useState("");
  const [all, setAll] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  const data = changed ?? loaded;

  async function send(row: string, work: () => Promise<HeldRows>, message: string) {
    if (busy) return;
    setBusy(true);
    setError(null);
    setDone("");
    try {
      setChanged(await work());
      setOpen(null);
      setDone(message);
      title.current?.focus(); // the button that had it is gone
    } catch (cause) {
      setError({ row, text: messageOf(cause) });
    } finally {
      setBusy(false);
    }
  }

  const mayChange = canEdit && data?.can_change === true;
  const rows = data ? (all ? data.rows : data.rows.slice(0, FIRST)) : [];
  return (
    <Card aria-labelledby="held-rows-title" className="min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="held-rows-title" ref={title} tabIndex={-1} className="font-semibold outline-none">The held rows</h3>
        {data && (data.waiting > 0
          ? <StatusBadge status="estimated" label={`${rowsText(data.waiting)} waiting`} />
          : <StatusBadge status="complete" label="None waiting" />)}
      </div>
      <p className="mt-1 max-w-prose text-sm text-muted-foreground">
        {data && !data.can_change
          ? "A newer import replaced this one, so its rows can no longer change."
          : "A row that waits is in no total. Say what it is, or upload the same file again after the app has learned to read it."}
      </p>
      <p role="status" className="text-sm font-medium text-status-complete-ink">{done}</p>
      {!data && (loadError
        ? (
          <p role="alert" className="mt-3 text-sm text-status-discrepancy-ink">
            The held rows could not be loaded. {loadError}{" "}
            <button type="button" className="underline underline-offset-4" onClick={retry}>Try again</button>
          </p>
        )
        : <p className="mt-3 text-sm text-muted-foreground">Loading the held rows…</p>)}
      {data && (
        <ul aria-label="Held rows" className="mt-3 divide-y border-t">
          {rows.map((row) => (
            <li key={row.id} className="py-3">
              <Facts row={row} fileName={fileName} />
              <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
                {row.decision ? (
                  <>
                    <Decided decision={row.decision} />
                    {mayChange && (
                      <Button
                        variant="ghost" size="sm" disabled={busy} aria-label={`Take back the decision about row ${row.row_number}`}
                        onClick={() => void send(
                          row.id, () => client.reopenHeldRows(uploadId, [row.id]), `Row ${row.row_number} waits again.`,
                        )}
                      >
                        <RotateCcw aria-hidden /> Take back
                      </Button>
                    )}
                  </>
                ) : row.choices.length === 0 ? (
                  <span className="text-muted-foreground">
                    {row.action === "upload_again"
                      ? "It belongs to no saved statement. Upload the same file again to have it read."
                      : "Nothing can be decided about this row."}
                  </span>
                ) : mayChange && open !== row.id && (
                  <Button
                    variant="outline" size="sm" aria-label={`Say what row ${row.row_number} is`}
                    onClick={() => {
                      setOpen(row.id);
                      setError(null);
                    }}
                  >
                    <PencilLine aria-hidden /> {row.action === "adjust" ? "Enter an adjustment" : "Say what it is"}
                  </Button>
                )}
              </div>
              {open === row.id && mayChange && (
                <DecideForm
                  row={row} same={sameRows(data.rows, row)} busy={busy} onCancel={() => setOpen(null)}
                  onDecide={(ids, what, amount) => void send(
                    row.id, () => client.decideHeldRows(uploadId, ids, what, amount),
                    `${rowsText(ids.length)} decided. ${ids.length === 1 ? "It now counts" : "They now count"} in Analytics.`,
                  )}
                />
              )}
              {error?.row === row.id && <p role="alert" className="mt-2 text-sm text-status-discrepancy-ink">{error.text}</p>}
            </li>
          ))}
        </ul>
      )}
      {data && data.rows.length > rows.length && (
        <Button variant="ghost" size="sm" onClick={() => setAll(true)}>Show {formatCount(data.rows.length)} rows</Button>
      )}
      {data && all && data.waiting + data.decided > data.rows.length && (
        <p className="text-xs text-muted-foreground">
          The first {formatCount(data.rows.length)} of {formatCount(data.waiting + data.decided)}. The others follow once these are decided.
        </p>
      )}
    </Card>
  );
}

/** The other rows that wait for the same reason, with the same label. */
const sameRows = (rows: HeldRowState[], row: HeldRowState) =>
  row.action !== "classify" || row.label === null ? [] : rows.filter((other) =>
    other.id !== row.id && !other.decision && other.action === "classify" && other.reason === row.reason && other.label === row.label);

function Facts({ row, fileName }: { row: HeldRowState; fileName: FileName }) {
  return (
    <div className="flex items-start justify-between gap-4 text-sm">
      <div className="min-w-0">
        <p className="font-medium wrap-anywhere">{row.label ?? "No label"}</p>
        <p className="text-muted-foreground">{row.detail}</p>
        <p className="num mt-0.5 text-xs wrap-anywhere text-muted-foreground">
          {fileName(row.file_id)}{row.sheet_number > 1 && `, sheet ${row.sheet_number}`}, row {row.row_number}
          {row.order_ref && `, order ${row.order_ref}`}
        </p>
      </div>
      {row.amount === null
        ? <span className="shrink-0 text-muted-foreground">No amount</span>
        : <Money value={row.amount} className="shrink-0 font-medium" />}
    </div>
  );
}

function Decided({ decision }: { decision: NonNullable<HeldRowState["decision"]> }) {
  const what = decision.classification === "left_out" ? "Left out" : CLASSIFICATION_LABEL[decision.classification];
  return (
    <>
      <StatusBadge status="complete" label={decision.kind === "adjustment" ? "Manual adjustment" : "Decided by hand"} />
      <span>
        {what}
        {decision.kind === "adjustment" && <>, <Money value={decision.amount} /> typed in</>}
        {decision.is_carried && <span className="text-muted-foreground"> (kept from the earlier import)</span>}
      </span>
    </>
  );
}

interface DecideFormProps {
  row: HeldRowState;
  same: HeldRowState[];
  busy: boolean;
  onDecide: (ids: string[], what: Classification, amount: string | null) => void;
  onCancel: () => void;
}

function DecideForm({ row, same, busy, onDecide, onCancel }: DecideFormProps) {
  const id = useId();
  const isTyped = row.action === "adjust";
  const [what, setWhat] = useState<Classification | "">(row.choices.length === 1 ? row.choices[0] : "");
  const [direction, setDirection] = useState<"in" | "out">("in");
  const [typed, setTyped] = useState("");
  const [withSame, setWithSame] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!what) return setProblem("Choose what this row is.");
    if (!isTyped) return onDecide([row.id, ...(withSame ? same.map((other) => other.id) : [])], what, null);
    const amount = parseAmountInput(typed);
    if (!amount.ok) return setProblem(amount.reason);
    onDecide([row.id], what, direction === "in" ? amount.value : negate(amount.value));
  }

  return (
    <form
      onSubmit={submit} noValidate aria-label={`Decide about row ${row.row_number}`}
      className="mt-2 space-y-3 rounded-lg border bg-subtle/50 p-4"
    >
      <div>
        <Label htmlFor={`${id}-what`} className="mb-1.5">What this row is</Label>
        <Select value={what} onValueChange={(value) => {
          setWhat(value as Classification);
          setProblem(null);
        }}>
          <SelectTrigger id={`${id}-what`} autoFocus className="w-full sm:w-80"><SelectValue placeholder="Choose one" /></SelectTrigger>
          <SelectContent>
            {row.choices.map((name) => <SelectItem key={name} value={name}>{CLASSIFICATION_LABEL[name]}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>
      {isTyped && (
        <>
          <p className="max-w-prose text-sm text-muted-foreground">
            No amount in AED could be read, so this row cannot simply be marked as resolved. The amount that you enter is
            saved as a manual adjustment. It counts in the payout and is marked there. It never makes a check against
            the report&apos;s total pass.
          </p>
          <Segmented
            label="Effect on the payout" value={direction} onValueChange={setDirection}
            options={[{ value: "in", label: "Raises the payout" }, { value: "out", label: "Lowers the payout" }]}
          />
          <div>
            <Label htmlFor={`${id}-amount`} className="mb-1.5">Amount (AED)</Label>
            <Input
              id={`${id}-amount`} inputMode="decimal" autoComplete="off" placeholder="0.00" value={typed} className="num sm:w-48"
              onChange={(event) => {
                setTyped(event.target.value);
                setProblem(null);
              }}
              {...(problem && { "aria-invalid": true, "aria-describedby": `${id}-problem` })}
            />
          </div>
        </>
      )}
      {same.length > 0 && (
        <label className="flex items-start gap-2.5 text-sm">
          <input
            type="checkbox" checked={withSame} onChange={(event) => setWithSame(event.target.checked)}
            className="mt-0.5 size-4 accent-primary"
          />
          Also the {same.length === 1 ? "other row" : `${formatCount(same.length)} other rows`} with this label
        </label>
      )}
      {problem && <p id={`${id}-problem`} role="alert" className="text-sm text-status-discrepancy-ink">{problem}</p>}
      <div className="flex gap-2">
        <Button type="submit" size="sm" className="hover:bg-primary-hover" aria-disabled={busy}>{busy ? "Saving…" : "Save the decision"}</Button>
        <Button type="button" variant="ghost" size="sm" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}
