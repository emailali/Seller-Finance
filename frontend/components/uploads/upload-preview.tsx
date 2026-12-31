"use client";

import Link from "next/link";
import { useId, useState } from "react";
import { Card } from "@/components/shared/card";
import { InCurrency } from "@/components/shared/money";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { UploadsApi } from "@/lib/api";
import type { Classification, ConfirmChoices, CurrencyCode, HeldRow, ImportResult, Preview, ReportType, SheetColumns, UnusedSheet } from "@/lib/types";
import { formatCount, formatMoment, rawFilesDeleted, REPORT, rowsText } from "@/lib/uploads";
import { ChangeCurrency, ConfirmCurrency } from "./currency";
import { HeldRowsCard } from "./held-rows";
import { DecisionsCard, RebuildCard } from "./rebuild";
import { ReadingReport, Replaced, type FileActions, type FileName } from "./reading-report";
import { ReviewBox, type Said } from "./review-box";
import { ViewTitle } from "./view-title";

interface PreviewViewProps {
  preview: Preview;
  account: string;
  fileName: FileName;
  isSaving: boolean;
  error: string | null;
  onConfirm: (choices: ConfirmChoices) => void;
  /** For rows without any date. */
  onPeriod: (period: [string, string]) => void;
  /** Reads another sheet of a file in place of this one. Missing if this browser no longer has the file. */
  onReadSheet?: (sheet: UnusedSheet) => void;
  /** The same files again, in another currency. Missing if this browser no longer has them. */
  onReadIn?: (currency: CurrencyCode) => void;
  onUpload: () => void;
  actions: FileActions;
  onCancel: () => void;
}

const where = (fileName: FileName, { file_id, sheet }: { file_id: string; sheet: string | null }) =>
  sheet === null ? fileName(file_id) : `${fileName(file_id)}, sheet ${sheet}`;

/** Everything of the files that will not be saved, apart from the held rows. */
function NotRead({ preview, fileName, onReadSheet }: {
  preview: Preview; fileName: FileName; onReadSheet?: (sheet: UnusedSheet) => void;
}) {
  const dropped = preview.dropped_columns.filter(({ headers }) => headers.length > 0);
  const { missing_columns: missing, unused_sheets: unused } = preview;
  if (dropped.length + missing.length + unused.length === 0) return null;
  const columns = (list: SheetColumns[]) => (
    <ul className="mt-1 space-y-1 text-sm">
      {list.map((item) => (
        <li key={`${item.file_id}:${item.sheet}`} className="wrap-anywhere">
          <span className="text-muted-foreground">{where(fileName, item)}:</span> {item.headers.join(", ")}
        </li>
      ))}
    </ul>
  );
  return (
    <Card aria-labelledby="not-read-title">
      <h3 id="not-read-title" className="font-semibold">Not taken from the files</h3>
      {unused.length > 0 && (
        <>
          <h4 className="mt-3 text-sm font-medium">Sheets that are not part of this upload</h4>
          <ul className="mt-1 space-y-1 text-sm">
            {unused.map((sheet) => (
              <li key={`${sheet.file_id}:${sheet.sheet_number}`} className="wrap-anywhere">
                <span className="text-muted-foreground">{where(fileName, sheet)} ({rowsText(sheet.rows)}):</span>{" "}
                {sheet.report_type && sheet.report_type !== "unknown"
                  ? `${REPORT[sheet.report_type].title}. It is saved as a report of its own.`
                  : "not a report that the app knows."}
                {onReadSheet && sheet.rows > 1 && (
                  <Button
                    variant="outline" size="sm" className="mt-1 flex" onClick={() => onReadSheet(sheet)}
                    aria-label={`Read this tab instead: ${sheet.sheet ?? `sheet ${sheet.sheet_number}`}`}
                  >
                    Read this tab instead
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
      {missing.length > 0 && (
        <>
          <h4 className="mt-3 text-sm font-medium">Columns that are missing</h4>
          <p className="text-xs text-muted-foreground">Checks that need one of these are left out. The rows are still read.</p>
          {columns(missing)}
        </>
      )}
      {dropped.length > 0 && (
        <>
          <h4 className="mt-3 text-sm font-medium">Columns that are not saved</h4>
          <p className="text-xs text-muted-foreground">The app does not need them, or they can hold personal details.</p>
          {columns(dropped)}
        </>
      )}
    </Card>
  );
}

const keyOf = (row: Pick<HeldRow, "file_id" | "sheet_number" | "row_number">) => `${row.file_id}:${row.sheet_number}:${row.row_number}`;
/** In one order, so that the same choices are the same request. */
const sorted = <T,>(map: ReadonlyMap<string, T>) => [...map].toSorted(([a], [b]) => (a < b ? -1 : 1));

export function PreviewView({
  preview, account, fileName, isSaving, error, onConfirm, onPeriod, onReadSheet, onReadIn, onUpload, actions, onCancel,
}: PreviewViewProps) {
  const { converted, held_for_review: held } = preview.rows;
  const [said, setSaid] = useState<ReadonlyMap<string, Said>>(new Map());
  const [labels, setLabels] = useState<ReadonlyMap<string, Classification>>(new Map());
  const rows = new Map(preview.held_for_review.items.map((row) => [keyOf(row), row]));
  const counted = [...said.values()].filter(({ classification }) => classification !== "left_out").length;
  const { rebuild, seller, currency } = preview;
  const [chosen, setChosen] = useState(currency);
  const [isMine, setIsMine] = useState(false);
  const [useReport, setUseReport] = useState<ReadonlySet<string>>(new Set());
  const conflicts = preview.decisions.filter(({ fate }) => fate === "conflict").length;
  const isSame = rebuild?.changes_nothing === true && !preview.can_repeat && useReport.size + said.size + labels.size === 0;
  const hasRows = converted + counted > 0;
  const canSave = hasRows && preview.preview_fingerprint !== null;
  const confirm = () => onConfirm({
    ...(currency && { currency }),
    ...(useReport.size > 0 && { useReport: [...useReport].toSorted() }),
    ...(said.size > 0 && { rows: sorted(said).map(([key, choice]) => {
      const { file_id, sheet_number, row_number } = rows.get(key)!;
      return { file_id, sheet_number, row_number, ...choice };
    }) }),
    ...(labels.size > 0 && { labels: sorted(labels).map(([label, classification]) => ({ label, classification })) }),
    ...(isSame && { rebuildAnyway: true }),
    ...(seller.is_other && { otherSeller: true }),
  });
  const choose = (id: string, report: boolean) => setUseReport((current) => {
    const next = new Set(current);
    if (report) next.add(id);
    else next.delete(id);
    return next;
  });
  return (
    <InCurrency code={currency}>
      <div className="space-y-4">
        <div>
          <ViewTitle>Preview: {REPORT[preview.report_type].title}</ViewTitle>
          <p className="mt-1 text-sm text-muted-foreground">For {account}. Nothing is saved yet.</p>
        </div>
        {rebuild && <RebuildCard rebuild={rebuild} isDone={false} />}
        <DecisionsCard decisions={preview.decisions} useReport={useReport} onChoose={choose} />
        <ReadingReport
          reading={preview} files={preview.upload.files} fileName={fileName} actions={actions} labels={labels}
          onLabel={preview.report_type !== "amazon_ae_settlement_v2" ? undefined : (label, what) => setLabels((current) => {
            const next = new Map(current);
            if (what) next.set(label, what);
            else next.delete(label);
            return next;
          })}
          review={
            <ReviewBox
              rows={preview.held_for_review.items.map((row) => ({ ...row, key: keyOf(row) }))} held={held} converted={converted}
              fileName={fileName} canEdit={!isSaving} said={said} onUpload={onUpload}
              onSay={(keys, choice) => setSaid((current) => new Map([...current, ...keys.map((key) => [key, choice] as const)]))}
              onUndo={(key) => setSaid((current) => new Map([...current].filter(([other]) => other !== key)))}
            />
          }
        />
        {seller.is_other && (
          <Card aria-labelledby="seller-title" className="border-status-estimated/50">
            <h3 id="seller-title" className="font-semibold">Is this the right account?</h3>
            <p className="mt-1 max-w-prose text-sm">
              {seller.known.length > 0
                ? <>These files name seller <span className="num">{seller.found.join(", ")}</span>. The reports saved for {account} name <span className="num">{seller.known.join(", ")}</span>.</>
                : <>These files name more than one seller: <span className="num">{seller.found.join(", ")}</span>.</>}
            </p>
            <label className="mt-3 flex items-start gap-2.5 text-sm">
              <input type="checkbox" checked={isMine} onChange={(event) => setIsMine(event.target.checked)} className="mt-0.5 size-4 accent-primary" />
              They belong to {account}
            </label>
          </Card>
        )}
        {canSave && <Replaced replaces={preview.replaces} isDone={false} />}
        <NotRead preview={preview} fileName={fileName} onReadSheet={onReadSheet} />
        <Card aria-labelledby="confirm-title">
          <h3 id="confirm-title" className="font-semibold">{preview.needs_period ? "Which dates is this for?" : !canSave ? "There is nothing to save" : isSame ? "Save it again?" : "Save this?"}</h3>
          {preview.needs_period ? (
            <PeriodForm onPeriod={onPeriod} />
          ) : !hasRows ? (
            <p className="mt-1 max-w-prose text-sm text-muted-foreground">
              No row could be converted. {held > 0 && "Decide about a held row above, or cancel this upload. "}You can upload the same file again at any time.
            </p>
          ) : isSame ? (
            <p className="mt-1 max-w-prose text-sm text-muted-foreground">
              This file is already saved, and the app reads it exactly as before. You can cancel this upload,{" "}
              {conflicts > 0 && "choose the report for a conflict above, "}or replace what was saved anyway. The earlier version stays in
              the history, and nothing counts twice.
            </p>
          ) : (
          <p className="mt-1 max-w-prose text-sm text-muted-foreground">
            {converted > 0
              ? `Confirming saves the ${formatCount(converted)} converted ${converted === 1 ? "row" : "rows"}`
              : "Confirming saves the rows that you decided about"}
            {held > said.size && ` and keeps ${formatCount(held - said.size)} held ${held - said.size === 1 ? "row" : "rows"} apart for review`}.
            The app does not keep these files, so keep your own copy.
            {held > said.size && " You can decide later about the held rows, or upload the same file again."}
            {said.size + labels.size > 0 && ` Your ${said.size + labels.size === 1 ? "choice is" : `${formatCount(said.size + labels.size)} choices are`} saved with it.`}
            {useReport.size > 0 && ` For ${rowsText(useReport.size)} the report takes the place of the earlier decision.`}
          </p>
          )}
          {canSave && currency && chosen && (
            <ConfirmCurrency
              read={currency} upload={preview.upload} value={chosen} onChange={setChosen} onReadIn={onReadIn} disabled={isSaving}
            />
          )}
          {error && <p role="alert" className="mt-3 text-sm text-status-discrepancy-ink">{error}</p>}
          <div className="mt-4 flex flex-wrap items-center gap-2">
            {canSave && (
              <TactileButton onClick={confirm} aria-disabled={isSaving} disabled={(seller.is_other && !isMine) || chosen !== currency} className="hover:bg-primary-hover">
                {isSaving ? "Saving…" : isSame ? "Replace / rebuild anyway" : currency ? `Confirm ${currency} and save` : "Confirm and save"}
              </TactileButton>
            )}
            <Button variant="outline" onClick={onCancel} disabled={isSaving}>Cancel this upload</Button>
            <p role="status" className="text-sm text-muted-foreground">
              {isSaving && "A large report can take a minute. Please keep this page open."}
            </p>
          </div>
        </Card>
      </div>
    </InCurrency>
  );
}

/** Nothing is guessed: without a date in the rows, only the person knows the period. */
function PeriodForm({ onPeriod }: { onPeriod: (period: [string, string]) => void }) {
  const id = useId();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const isBackwards = from !== "" && to !== "" && to < from;
  return (
    <form
      className="mt-1 space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (from && to && !isBackwards) onPeriod([from, to]);
      }}
    >
      <p className="max-w-prose text-sm text-muted-foreground">
        No row of this file has a date, so the app cannot tell when the money belongs. Give the first and the last day that
        the file covers.
      </p>
      <div className="flex flex-wrap gap-4">
        {([["First day", from, setFrom], ["Last day", to, setTo]] as const).map(([label, value, set]) => (
          <div key={label}>
            <Label htmlFor={`${id}-${label}`} className="mb-1.5">{label}</Label>
            <Input id={`${id}-${label}`} type="date" className="num" value={value} onChange={(event) => set(event.target.value)} />
          </div>
        ))}
      </div>
      {isBackwards && <p role="alert" className="text-sm text-status-discrepancy-ink">The last day is before the first day.</p>}
      <TactileButton type="submit" className="hover:bg-primary-hover" disabled={!from || !to || isBackwards}>Use these dates</TactileButton>
    </form>
  );
}

interface ResultViewProps {
  result: ImportResult;
  client: UploadsApi;
  canEdit: boolean;
  account: string;
  fileName: FileName;
  /** Other reports in the same files. Only while this browser still has the files. */
  others: ReportType[];
  onRead: (report: ReportType) => void;
  /** Missing if it cannot be changed. */
  onCurrency?: (to: CurrencyCode, from: CurrencyCode) => Promise<void>;
  onUpload: () => void;
  actions: FileActions;
  onDone: () => void;
}

export function ResultView({ result, client, canEdit, account, fileName, others, onRead, onCurrency, onUpload, actions, onDone }: ResultViewProps) {
  const { converted, held_for_review: held } = result.rows;
  return (
    <InCurrency code={result.upload.currency}>
      <div className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <ViewTitle>Saved: {REPORT[result.report_type].title}</ViewTitle>
            <p className="mt-1 text-sm text-muted-foreground">
              For {account}, on {formatMoment(result.confirmed_at)}. {rowsText(converted)} saved
              {held > 0 && ` and ${formatCount(held)} held for review`}.{" "}
              {rawFilesDeleted(result.upload)
                ? "The raw files were deleted."
                : "The raw files are not deleted yet. The app keeps trying."}
            </p>
          </div>
          <Button variant="outline" onClick={onDone}>Back to uploads</Button>
        </div>
        {others.length > 0 && (
          <Card aria-labelledby="others-title">
            <h3 id="others-title" className="font-semibold">These files hold more</h3>
            <p className="mt-1 max-w-prose text-sm text-muted-foreground">
              Each report is saved on its own. Go on with the next one, and you see its preview before anything is saved.
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              {others.map((report) => (
                <Button key={report} variant="outline" className="h-auto min-h-9 whitespace-normal" onClick={() => onRead(report)}>
                  Read the {REPORT[report].title}
                </Button>
              ))}
            </div>
          </Card>
        )}
        <ChangeCurrency upload={result.upload} onChange={onCurrency} />
        {result.rebuild && <RebuildCard rebuild={result.rebuild} isDone />}
        <DecisionsCard
          decisions={result.decisions}
          useReport={new Set(result.decisions.filter((item) => item.follows_report).map((item) => item.decision_id))}
        />
        <ReadingReport
          reading={result} files={result.upload.files} fileName={fileName} actions={actions}
          heldRows={(
            <HeldRowsCard
              uploadId={result.upload.id} client={client} canEdit={canEdit} fileName={fileName} converted={converted} onUpload={onUpload}
            />
          )}
        />
        <Replaced replaces={result.replaced} isDone />
        <p className="text-sm text-muted-foreground">
          This shows the upload as it was when it was saved, apart from the list of held rows. Its
          figures are in <Link href="/analytics" className="font-medium text-primary-ink underline-offset-4 hover:underline">Analytics</Link>.
        </p>
      </div>
    </InCurrency>
  );
}
