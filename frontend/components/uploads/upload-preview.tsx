"use client";

import Link from "next/link";
import { Card } from "@/components/shared/card";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import type { ImportResult, Preview, SheetColumns } from "@/lib/types";
import { formatCount, formatMoment, rawFilesDeleted, REPORT, rowsText } from "@/lib/uploads";
import { ReadingReport, Replaced, type FileName } from "./reading-report";
import { ViewTitle } from "./view-title";

interface PreviewViewProps {
  preview: Preview;
  account: string;
  fileName: FileName;
  isSaving: boolean;
  error: string | null;
  onConfirm: () => void;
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
                  ? `${REPORT[sheet.report_type].title}. To save it too, upload this file again and choose that report.`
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
  return (
    <div className="space-y-4">
      <div>
        <ViewTitle>Preview: {REPORT[preview.report_type].title}</ViewTitle>
        <p className="mt-1 text-sm text-muted-foreground">For {account}. Nothing is saved yet.</p>
      </div>
      <ReadingReport reading={preview} fileName={fileName} />
      <Replaced replaces={preview.replaces} isDone={false} />
      <NotRead preview={preview} fileName={fileName} />
      <Card aria-labelledby="confirm-title">
        <h3 id="confirm-title" className="font-semibold">{converted > 0 ? "Save this?" : "There is nothing to save"}</h3>
        {converted === 0 ? (
          <p className="mt-1 max-w-prose text-sm text-muted-foreground">
            No row could be converted. Cancel this upload. You can upload the same file again at any time.
          </p>
        ) : (
        <p className="mt-1 max-w-prose text-sm text-muted-foreground">
          Confirming saves the {formatCount(converted)} converted {converted === 1 ? "row" : "rows"}
          {held > 0 && ` and keeps the ${formatCount(held)} held ${held === 1 ? "row" : "rows"} apart for review`}.
          The app cannot read these files again later, so keep your own copy.
          {held > 0 && " If too much is held, cancel instead: a file that was saved is not taken a second time."}
        </p>
        )}
        {error && <p role="alert" className="mt-3 text-sm text-status-discrepancy-ink">{error}</p>}
        <div className="mt-4 flex flex-wrap items-center gap-2">
          {converted > 0 && (
            <TactileButton onClick={onConfirm} aria-disabled={isSaving} className="hover:bg-primary-hover">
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
  account: string;
  fileName: FileName;
  onDone: () => void;
}

export function ResultView({ result, account, fileName, onDone }: ResultViewProps) {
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
      <ReadingReport reading={result} fileName={fileName} />
      <Replaced replaces={result.replaced} isDone />
      <p className="text-sm text-muted-foreground">
        This shows the upload as it was when it was saved. Its
        figures are in <Link href="/analytics" className="font-medium text-primary-ink underline-offset-4 hover:underline">Analytics</Link>.
      </p>
    </div>
  );
}
