"use client";

import { useId, useState } from "react";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { Identification, ReportSheet, ReportType } from "@/lib/types";
import { fieldLabel, fieldsOf, formatCount, REPORT, rowsText, type SheetWish } from "@/lib/uploads";
import type { FileName } from "./reading-report";

const NONE = "none";
const LOOKS: Partial<Record<string, string>> = { amount: "amounts", number: "numbers", date: "dates", text: "text", empty: "nothing" };

interface Tab {
  key: string;
  fileId: string;
  sheet: ReportSheet;
}

interface ColumnMatcherProps {
  found: Identification;
  fileName: FileName;
  /** Reports that the chosen account can have. */
  reports: ReportType[];
  /** The sheet that the person asked for. */
  wished: SheetWish[];
  onMatch: (report: ReportType, sheets: SheetWish[]) => void;
  onCancel: () => void;
}

const tabName = (sheet: ReportSheet) => sheet.name ?? `Sheet ${sheet.number}`;
const layoutOf = (sheet: ReportSheet) => JSON.stringify(sheet.columns.map(({ header }) => header));

/** Only what fits the report, and each field once. */
function prefill(sheet: ReportSheet, report: ReportType | ""): Record<string, string> {
  if (!report) return {};
  const { fields } = fieldsOf(report);
  const taken = new Set<string>();
  return Object.fromEntries(sheet.columns.flatMap(({ number, field, suggested }) => {
    const name = field ?? suggested;
    if (!name || !fields.includes(name) || taken.has(name)) return [];
    taken.add(name);
    return [[String(number), name]];
  }));
}

/** The person says once which column is which. Nothing is read before that, and the app remembers the layout. */
export function ColumnMatcher({ found, fileName, reports, wished, onMatch, onCancel }: ColumnMatcherProps) {
  const id = useId();
  const tabs: Tab[] = found.files.flatMap((file) => file.problem ? [] : file.sheets.flatMap((sheet) =>
    sheet.columns.length > 0 ? [{ key: `${file.file_id}:${sheet.number}`, fileId: file.file_id, sheet }] : []));
  const shaOf = (fileId: string) => found.upload.files.find((file) => file.id === fileId)?.sha256 ?? "";
  const best = tabs.find(({ fileId, sheet }) =>
    wished.some((wish) => wish.sha256 === shaOf(fileId) && wish.sheetNumber === sheet.number))
    ?? tabs.toSorted((a, b) =>
      Number(b.sheet.suggested_report !== null) - Number(a.sheet.suggested_report !== null) || b.sheet.rows - a.sheet.rows)[0];
  const guess = (tab: Tab | undefined) => {
    const kind = tab?.sheet.suggested_report;
    return kind && reports.includes(kind) ? kind : "";
  };
  const [tab, setTab] = useState(best);
  const [report, setReport] = useState<ReportType | "">(guess(best));
  const [columns, setColumns] = useState(() => (best ? prefill(best.sheet, guess(best)) : {}));

  if (!tab)
    return (
      <>
        <p className="mt-1 text-sm">These files have no table with column names, so there is nothing to match.</p>
        <Button variant="outline" className="mt-4" onClick={onCancel}>Cancel this upload</Button>
      </>
    );

  const { fields, needed } = report ? fieldsOf(report) : { fields: [], needed: [] };
  const used = new Set(Object.values(columns));
  const missing = needed.filter((group) => !group.some((field) => used.has(field)));
  const shown = tab.sheet.columns.filter(({ looks_like: looks, number }) => looks !== "empty" || columns[number]);
  const hidden = tab.sheet.columns.length - shown.length;
  const alike = tabs.filter((other) => other.fileId !== tab.fileId && layoutOf(other.sheet) === layoutOf(tab.sheet));

  function openTab(key: string) {
    const next = tabs.find((item) => item.key === key)!;
    setTab(next);
    setReport(guess(next));
    setColumns(prefill(next.sheet, guess(next)));
  }

  return (
    <form
      className="mt-4 space-y-5 pointer-coarse:[&_button]:min-h-11"
      onSubmit={(event) => {
        event.preventDefault();
        if (!report || missing.length > 0) return;
        onMatch(report, [tab, ...alike].map(({ fileId, sheet }) => ({ sha256: shaOf(fileId), sheetNumber: sheet.number, columns })));
      }}
    >
      {tabs.length > 1 && (
        <div>
          <Label htmlFor={`${id}-tab`} className="mb-1.5">Table to read</Label>
          <Select value={tab.key} onValueChange={openTab}>
            <SelectTrigger id={`${id}-tab`} className="w-full sm:w-96"><SelectValue /></SelectTrigger>
            <SelectContent>
              {tabs.map(({ key, fileId, sheet }) => (
                <SelectItem key={key} value={key}>{fileName(fileId)}, {tabName(sheet)} ({rowsText(sheet.rows)})</SelectItem>
              ))}
            </SelectContent>
          </Select>
          {alike.length > 0 && (
            <p className="mt-1 text-xs text-muted-foreground">
              {alike.length === 1 ? "1 other file has" : `${formatCount(alike.length)} other files have`} the same columns, and will be read the same way.
            </p>
          )}
        </div>
      )}
      <div>
        <Label htmlFor={`${id}-report`} className="mb-1.5">What this table is</Label>
        <Select value={report} onValueChange={(kind) => {
          setReport(kind as ReportType);
          setColumns(prefill(tab.sheet, kind as ReportType));
        }}>
          <SelectTrigger id={`${id}-report`} className="w-full sm:w-96"><SelectValue placeholder="Choose the closest report" /></SelectTrigger>
          <SelectContent>
            {reports.map((kind) => <SelectItem key={kind} value={kind}>{REPORT[kind].title}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>
      {report && (
        <fieldset>
          <legend className="text-sm font-medium">Columns of the file</legend>
          <p className="mt-0.5 text-xs text-muted-foreground">
            A column that is not used is not saved. Leave out names, addresses and phone numbers of buyers.
            {hidden > 0 && ` ${formatCount(hidden)} empty ${hidden === 1 ? "column is" : "columns are"} not listed.`}
          </p>
          <ul className="mt-2 divide-y border-y">
            {shown.map(({ number, header, looks_like: looks }) => (
              <li key={number} className="grid gap-x-4 gap-y-1.5 py-2.5 sm:grid-cols-[minmax(0,1fr)_16rem] sm:items-center">
                <div className="min-w-0">
                  <Label htmlFor={`${id}-${number}`} className="block leading-snug wrap-anywhere">{header || `Column ${number}, without a name`}</Label>
                  {looks && LOOKS[looks] && <p className="text-xs text-muted-foreground">Holds {LOOKS[looks]}</p>}
                </div>
                <Select
                  value={columns[number] ?? NONE}
                  onValueChange={(field) => setColumns((current) => ({
                    ...Object.fromEntries(Object.entries(current).filter(([other]) => other !== String(number))),
                    ...(field !== NONE && { [number]: field }),
                  }))}
                >
                  <SelectTrigger id={`${id}-${number}`} className="w-full"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value={NONE}>Do not use</SelectItem>
                    {fields.map((field) => (
                      <SelectItem key={field} value={field} disabled={used.has(field) && columns[number] !== field}>{fieldLabel(field)}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </li>
            ))}
          </ul>
        </fieldset>
      )}
      <div role="status" className="text-sm">
        {report && missing.length > 0 && (
          <>
            <p>This report still needs:</p>
            <ul className="mt-1 list-disc pl-5">
              {missing.map((group) => <li key={group.join()}>{group.map(fieldLabel).join(" or ")}</li>)}
            </ul>
          </>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        <TactileButton type="submit" className="hover:bg-primary-hover" disabled={!report || missing.length > 0}>Read with these columns</TactileButton>
        <Button type="button" variant="outline" onClick={onCancel}>Cancel this upload</Button>
      </div>
    </form>
  );
}
