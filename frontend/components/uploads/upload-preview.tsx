"use client";

import Link from "next/link";
import { useState } from "react";
import { Card } from "@/components/shared/card";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import type { UploadsApi } from "@/lib/api";
import type { ImportResult, Preview, ReportType, SheetColumns } from "@/lib/types";
import { formatCount, formatMoment, rawFilesDeleted, REPORT, rowsText } from "@/lib/uploads";
import { HeldRowsCard } from "./held-rows";
import { DecisionsCard, RebuildCard } from "./rebuild";
import { ReadingReport, Replaced, type FileName } from "./reading-report";
import { ViewTitle } from "./view-title";

interface PreviewViewProps {
  preview: Preview;
  account: string;
  fileName: FileName;
  isSaving: boolean;
  error: string | null;
  /** With the ids of the decisions that are given up for the new reading. */
  onConfirm: (useReport: string[]) => void;
  onCancel: () => void;
}

const where = (fileName: FileName, { file_id, sheet }: { file_id: string; sheet: string | null }) =>
  sheet === null ? fileName(file_id) : `${fileName(file_id)}, sheet ${sheet}`;

/** Everything of the files that will not be saved, apart from the held rows. */
function NotRead({ preview, fileName }: { preview: Preview; fileName: FileName }) {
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
              <li key={`${sheet.file_id}:${sheet.sheet}`} className="wrap-anywhere">
                <span className="text-muted-foreground">{where(fileName, sheet)}:</span>{" "}
                {sheet.report_type && sheet.report_type !== "unknown"
                  ? `${REPORT[sheet.report_type].title}. Each upload saves one report, so this one can follow after it.`
                  : "not a report that the app knows."}
              </li>
            ))}
          </ul>
        </>
      )}
      {missing.length > 0 && (
        <>
          <h4 className="mt-3 text-sm font-medium">Columns that are missing</h4>
          <p className="text-xs text-muted-foreground">Rows that need one of these are held for review.</p>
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

export function PreviewView({ preview, account, fileName, isSaving, error, onConfirm, onCancel }: PreviewViewProps) {
  const { converted, held_for_review: held } = preview.rows;
  const { rebuild } = preview;
  const [useReport, setUseReport] = useState<ReadonlySet<string>>(new Set());
  const conflicts = preview.decisions.filter(({ fate }) => fate === "conflict").length;
  const isSame = rebuild?.changes_nothing === true && useReport.size === 0;
  const canSave = converted > 0 && !isSame;
  const choose = (id: string, report: boolean) => setUseReport((current) => {
    const next = new Set(current);
    if (report) next.add(id);
    else next.delete(id);
    return next;
  });
  return (
    <div className="space-y-4">
      <div>
        <ViewTitle>Preview: {REPORT[preview.report_type].title}</ViewTitle>
        <p className="mt-1 text-sm text-muted-foreground">For {account}. Nothing is saved yet.</p>
      </div>
      {rebuild && <RebuildCard rebuild={rebuild} isDone={false} />}
      <DecisionsCard decisions={preview.decisions} useReport={useReport} onChoose={choose} />
      <ReadingReport reading={preview} files={preview.upload.files} fileName={fileName} />
      {canSave && <Replaced replaces={preview.replaces} isDone={false} />}
      <NotRead preview={preview} fileName={fileName} />
      <Card aria-labelledby="confirm-title">
        <h3 id="confirm-title" className="font-semibold">{canSave ? "Save this?" : "There is nothing to save"}</h3>
        {converted === 0 ? (
          <p className="mt-1 max-w-prose text-sm text-muted-foreground">
            No row could be converted. Cancel this upload. You can upload the same file again at any time.
          </p>
        ) : isSame ? (
          <p className="mt-1 max-w-prose text-sm text-muted-foreground">
            This file is already saved, and the app reads it exactly as before. Cancel this upload. You can say what the
            held rows are on the page of the saved upload{conflicts > 0 && ", or choose the report for a conflict above"}.
          </p>
        ) : (
        <p className="mt-1 max-w-prose text-sm text-muted-foreground">
          Confirming saves the {formatCount(converted)} converted {converted === 1 ? "row" : "rows"}
          {held > 0 && ` and keeps the ${formatCount(held)} held ${held === 1 ? "row" : "rows"} apart for review`}.
          The app does not keep these files, so keep your own copy.
          {held > 0 && " You can say later what the held rows are, or upload the same file again."}
          {useReport.size > 0 && ` For ${rowsText(useReport.size)} the report takes the place of the earlier decision.`}
        </p>
        )}
        {error && <p role="alert" className="mt-3 text-sm text-status-discrepancy-ink">{error}</p>}
        <div className="mt-4 flex flex-wrap items-center gap-2">
          {canSave && (
            <TactileButton onClick={() => onConfirm([...useReport])} aria-disabled={isSaving} className="hover:bg-primary-hover">
              {isSaving ? "Saving…" : "Confirm and save"}
            </TactileButton>
          )}
          <Button variant="outline" onClick={onCancel} disabled={isSaving}>Cancel this upload</Button>
          <p role="status" className="text-sm text-muted-foreground">
            {isSaving && "A large report can take a minute. Please keep this page open."}
          </p>
        </div>
      </Card>
    </div>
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
  onDone: () => void;
}

export function ResultView({ result, client, canEdit, account, fileName, others, onRead, onDone }: ResultViewProps) {
  const { converted, held_for_review: held } = result.rows;
  return (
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
            Each upload saves one report. Go on with the next one, and you see its preview before anything is saved.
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
      {result.rebuild && <RebuildCard rebuild={result.rebuild} isDone />}
      <DecisionsCard
        decisions={result.decisions}
        useReport={new Set(result.decisions.filter((item) => item.follows_report).map((item) => item.decision_id))}
      />
      <ReadingReport
        reading={result} files={result.upload.files} fileName={fileName}
        heldRows={<HeldRowsCard uploadId={result.upload.id} client={client} canEdit={canEdit} fileName={fileName} />}
      />
      <Replaced replaces={result.replaced} isDone />
      <p className="text-sm text-muted-foreground">
        This shows the upload as it was when it was saved, apart from the list of held rows. Its
        figures are in <Link href="/analytics" className="font-medium text-primary-ink underline-offset-4 hover:underline">Analytics</Link>.
      </p>
    </div>
  );
}
