"use client";

import { RotateCcw } from "lucide-react";
import { useCallback, useRef, useState } from "react";
import { Card } from "@/components/shared/card";
import { Money } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { useAsync } from "@/hooks/use-async";
import type { UploadsApi } from "@/lib/api";
import { CLASSIFICATION_LABEL } from "@/lib/analytics";
import type { HeldRows, HeldRowState } from "@/lib/types";
import { formatCount, rowsText } from "@/lib/uploads";
import type { FileName } from "./reading-report";
import { ReviewBox } from "./review-box";

const FIRST = 20;

interface HeldRowsCardProps {
  uploadId: string;
  client: UploadsApi;
  canEdit: boolean;
  converted: number;
  onUpload: () => void;
  fileName: FileName;
}

const messageOf = (cause: unknown) => (cause instanceof Error ? cause.message : "Something went wrong.");

/** The held rows of a saved upload as they are now, and the place to say what they are. */
export function HeldRowsCard({ uploadId, client, canEdit, converted, onUpload, fileName }: HeldRowsCardProps) {
  const load = useCallback(() => client.heldRows(uploadId), [client, uploadId]);
  const { data: loaded, error: loadError, retry } = useAsync(load);
  const [changed, setChanged] = useState<HeldRows | null>(null);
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
    <>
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
          : "A row that waits is in no total. Decide about it below, or upload the same file again."}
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
                ) : (
                  <StatusBadge status="estimated" label="Waiting" />
                )}
              </div>
              {row.decision && error?.row === row.id && <p role="alert" className="mt-2 text-sm text-status-discrepancy-ink">{error.text}</p>}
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
    {data && data.can_change && (
      <ReviewBox
        rows={data.rows.filter((row) => !row.decision).map((row) => ({ ...row, key: row.id }))} held={data.waiting}
        converted={converted} fileName={fileName} canEdit={mayChange} busy={busy} onUpload={onUpload}
        error={error && { key: error.row, text: error.text }}
        onSay={(ids, { classification, amount }) => send(
          ids[0], () => client.decideHeldRows(uploadId, ids, classification, amount),
          classification === "left_out"
            ? `${rowsText(ids.length)} skipped.`
            : `${rowsText(ids.length)} decided. ${ids.length === 1 ? "It now counts" : "They now count"} in Analytics.`,
        )}
      />
    )}
    </>
  );
}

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
