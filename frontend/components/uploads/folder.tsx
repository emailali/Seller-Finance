"use client";

import Link from "next/link";
import { useId, useState } from "react";
import { useFilters } from "@/components/layout/filters-provider";
import { CurrencySelect } from "@/components/shared/currency-select";
import { Card } from "@/components/shared/card";
import { StatusBadge } from "@/components/shared/status-badge";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { monthsOf } from "@/lib/period";
import type { CurrencyCode, DataStatus, Identification, Preview, ReportType, Upload } from "@/lib/types";
import { failureLabel, formatCount, REPORT, rowsText, STEPS, type Choice, type Outcome, type Step } from "@/lib/uploads";
import type { ChosenFile } from "./file-picker";
import { ViewTitle } from "./view-title";

/** One report of a folder. It has an upload of its own, so each can be looked at, saved or left out alone. */
export interface Part {
  key: string;
  /** Null for a file that the app does not know yet. */
  kind: ReportType | null;
  files: ChosenFile[];
  wish: Omit<Choice, "accountId">;
  step: Step | "wait" | "save" | null;
  outcome: PartOutcome | null;
}
export type PartOutcome =
  | (Outcome & { key?: string })
  | { at: "stopped"; id: string | null; message: string }
  | { at: "left_out" };

/** Every report in the files, or nothing to split if they hold just one. The one that is being read is the first. */
export function split(found: Identification, files: ChosenFile[], wish: Part["wish"]): Part[] {
  const reportsOf = new Map(found.files.map(({ file_id, reports }) => [
    found.upload.files.find(({ id }) => id === file_id)?.sha256, reports,
  ]));
  const kinds = [...new Set([...(found.report_type ? [found.report_type] : []), ...found.files.flatMap(({ reports }) => reports)])];
  if (kinds.length === 0) return [];
  const known = kinds.map((kind, index): Part => ({
    key: kind, kind, wish: index === 0 ? wish : { ...wish, report: kind }, step: index === 0 ? "identify" : "wait", outcome: null,
    files: files.filter(({ sha256 }) => reportsOf.get(sha256 ?? "")?.includes(kind)),
  }));
  const isUnknown = ({ sha256 }: ChosenFile) => {
    const file = found.files.find(({ file_id }) => found.upload.files.some(({ id, sha256: sha }) => id === file_id && sha === sha256));
    // A file that could not be opened is no question. Its reason stands next to the first report.
    return file?.reports.length === 0 && (file.problem === null || file.problem.code === "unknown_report");
  };
  return [
    ...known,
    ...files.filter(isUnknown).map((file): Part => ({ key: file.key, kind: null, files: [file], wish, step: "wait", outcome: null })),
  ];
}

const hasNothingNew = (preview: Preview) => preview.rebuild?.changes_nothing === true && !preview.can_repeat;
/** Can be saved without a look at it: nothing is asked, and it is not the reading that is saved already. */
export const isReady = ({ outcome, step }: Part) =>
  step === null && outcome?.at === "preview" && outcome.preview.preview_fingerprint !== null && outcome.preview.rows.converted > 0
  && !hasNothingNew(outcome.preview) && !outcome.preview.seller.is_other;

const currencyOf = ({ outcome }: Part) => (outcome?.at === "preview" ? outcome.preview.currency : null);
/** Those that one answer can settle. A report that names several currencies is looked at by itself. */
const asksCurrency = ({ outcome, step }: Part) =>
  step === null && outcome?.at === "choose" && outcome.found?.needs === "currency"
  && ["missing", "partly", "unclear", undefined].includes(outcome.found.currency_found?.found);

interface Shown {
  status: DataStatus;
  label: string;
  text: string;
  /** What the button to look at it says. Without it there is nothing to look at. */
  open?: string;
}

const QUESTION: Partial<Record<string, string>> = {
  missing: "The file does not name its currency", mixed: "The file names more than one currency",
  not_possible: "Its currency has three decimals, which the app cannot keep yet",
};

function describe({ outcome, step, files }: Part): Shown {
  if (step === "wait") return { status: "incomplete", label: "Waiting", text: "Comes next" };
  if (step === "save") return { status: "estimated", label: "Saving", text: "Being saved" };
  if (step !== null || !outcome) return { status: "estimated", label: "Reading", text: step ? STEPS[step as Step] : "Being read" };
  switch (outcome.at) {
    case "preview": {
      const { rows, needs_period, seller, currency } = outcome.preview;
      const held = rows.held_for_review > 0 ? `, ${formatCount(rows.held_for_review)} held for review` : "";
      const text = `${rowsText(rows.converted)} read${currency ? ` in ${currency}` : ""}${held}`;
      if (seller.is_other) return { status: "discrepancy", label: "Another seller", text: "It names another seller than the saved reports", open: "Decide" };
      if (needs_period) return { status: "estimated", label: "One question", text: "No row has a date", open: "Answer" };
      if (hasNothingNew(outcome.preview)) return { status: "complete", label: "Already saved", text: "Nothing changes", open: "Look" };
      if (rows.converted === 0) return { status: "estimated", label: "Needs review", text, open: "Look" };
      return { status: rows.held_for_review > 0 ? "estimated" : "matched", label: "Ready to save", text, open: "Look" };
    }
    case "saved": {
      const { converted, held_for_review: held } = outcome.result.rows;
      return { status: "complete", label: "Saved", text: `${rowsText(converted)} saved${held > 0 ? `, ${formatCount(held)} held for review` : ""}`, open: "Look" };
    }
    case "choose":
      if (outcome.found?.needs === "replace")
        return { status: "complete", label: "Already saved", text: outcome.found.files.find(({ problem }) => problem?.code === "already_processed")?.problem?.detail
            ?? `${files.length === 1 ? "This file was" : "These files were"} saved before. Nothing changes`, open: "Read again" };
      if (outcome.found?.needs === "columns") return { status: "estimated", label: "One question", text: "The app does not know this layout yet", open: "Match columns" };
      return { status: "estimated", label: "One question", text: outcome.message ?? QUESTION[outcome.found?.currency_found?.found ?? "missing"] ?? "The currency is not clear", open: "Answer" };
    case "ended":
      return { status: "incomplete", label: "Not saved", text: `Nothing was saved, because ${failureLabel(outcome.upload.failure_code)}`, open: "Look" };
    case "left_out":
      return { status: "incomplete", label: "Left out", text: "Nothing of it was saved" };
    case "stopped":
      return { status: "discrepancy", label: "Stopped", text: outcome.message, open: "Try again" };
  }
}

interface FolderProps {
  parts: Part[];
  account: string;
  canSave: boolean;
  notSent: { name: string; reason: string }[];
  /** Files that no report could take, with the reason. */
  leftOut: { name: string; reason: string }[];
  onOpen: (part: Part) => void;
  onSaveAll: () => void;
  onCurrency: (parts: Part[], currency: CurrencyCode) => void;
  onDone: () => void;
}

/** All reports of one drop of files. Nothing is set aside because another file came with it. */
export function Folder({ parts, account, canSave, notSent, leftOut, onOpen, onSaveAll, onCurrency, onDone }: FolderProps) {
  const readyParts = parts.filter(isReady);
  const ready = readyParts.length;
  const codes = [...new Set(readyParts.flatMap((part) => currencyOf(part) ?? []))].toSorted();
  const asking = parts.filter(asksCurrency);
  /** The exact currencies that the person agreed to. More reports can still become ready after it. */
  const [agreed, setAgreed] = useState("");
  const mix = codes.map((code) => `${formatCount(readyParts.filter((part) => currencyOf(part) === code).length)} in ${code}`).join(", ");
  const isMixed = codes.length > 1;
  const isBusy = parts.some(({ step }) => step !== null);
  const saved = parts.filter(({ outcome }) => outcome?.at === "saved").length;
  const reading = parts.filter(({ step }) => step !== null && step !== "save").length;
  const bad = [...notSent, ...leftOut];
  const { setPreset, setCustomPeriod } = useFilters();
  // The page opens on the months of these statements, which are often not this month
  const months = monthsOf(parts.flatMap(({ outcome }) =>
    outcome?.at === "saved" ? outcome.result.converted.statements.flatMap(({ period_end: end }) => (end ? [end] : [])) : []));
  return (
    <div className="space-y-4">
      <Card aria-labelledby="folder-title" className="min-w-0 p-0">
        <div className="flex flex-wrap items-start justify-between gap-3 px-5 pt-5 pb-3">
          <div className="min-w-0">
            <ViewTitle id="folder-title">{formatCount(parts.length)} reports in these files</ViewTitle>
            <p className="mt-1 max-w-prose text-sm text-muted-foreground">
              For {account}. Each is saved as a report of its own, and they are compared with each other afterwards.
            </p>
          </div>
          <Button variant="outline" onClick={onDone}>Back to uploads</Button>
        </div>
        <ul className="divide-y border-t">
          {parts.map((part) => {
            const { status, label, text, open } = describe(part);
            const title = part.kind ? REPORT[part.kind].title : "A file that the app does not know yet";
            return (
              <li key={part.key} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-5 py-3">
                <div className="min-w-0 flex-1 basis-60">
                  <h3 className="text-sm font-medium">{title}</h3>
                  <p className="text-xs wrap-anywhere text-muted-foreground">{part.files.map(({ file }) => file.name).join(", ")}</p>
                  <p className="num mt-0.5 text-sm">{text.replace(/\.$/, "")}.</p>
                </div>
                <div className="flex items-center gap-3">
                  <StatusBadge status={status} label={label} />
                  {open && (
                    <Button variant="outline" size="sm" onClick={() => onOpen(part)} disabled={part.step !== null} aria-label={`${open}: ${title}`}>
                      {open}
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
        <div className="border-t px-5 py-4">
          <p role="status" className="text-sm">
            {reading > 0 ? `${formatCount(parts.length - reading)} of ${formatCount(parts.length)} are read.`
              : isBusy ? "Saving. Please keep this page open."
                : ready > 0 ? `${formatCount(ready)} ${ready === 1 ? "report is" : "reports are"} ready to save. Nothing of ${ready === 1 ? "it" : "them"} is saved yet.`
                  : saved > 0 ? "Everything that was ready is saved." : "Nothing is ready to save."}
          </p>
          {asking.length > 0 && canSave && !isBusy && (
            <CurrencyForAll key={asking.map(({ key }) => key).join()} parts={asking} suggested={codes.length === 1 ? codes[0] : ""} onChoose={(code) => onCurrency(asking, code)} />
          )}
          {ready > 0 && codes.length > 0 && !isBusy && (isMixed ? (
            <label className="mt-3 flex max-w-prose items-start gap-2.5 text-sm">
              <input
                type="checkbox" checked={agreed === mix} onChange={(event) => setAgreed(event.target.checked ? mix : "")}
                className="mt-0.5 size-4 accent-primary"
              />
              <span>
                These currencies are right: {mix}
                <span className="block text-xs text-muted-foreground">
                  They are saved apart and never added up. To read a report in another currency, open it first.
                </span>
              </span>
            </label>
          ) : (
            <p className="mt-1 max-w-prose text-sm">
              Every amount is read in <strong className="font-medium">{codes[0]}</strong>, and saving confirms that. To read a report in
              another currency, open it first.
            </p>
          ))}
          <p className="mt-1 max-w-prose text-xs text-muted-foreground">
            Held rows are kept apart for review and are in no confirmed figure. The app does not keep these files, so keep your own copies.
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            {canSave && ready > 0 && (
              <TactileButton className="hover:bg-primary-hover" disabled={isBusy || (isMixed && agreed !== mix)} onClick={onSaveAll}>
                {codes.length === 1 ? `Confirm ${codes[0]} and save` : "Save"} {ready === 1 ? "this report" : `all ${formatCount(ready)}`}
              </TactileButton>
            )}
            {saved > 0 && !isBusy && (
              <Link
                href="/payouts"
                onClick={() => {
                  if (!months) return;
                  setPreset("custom");
                  setCustomPeriod(months);
                }}
                className="text-sm font-medium text-primary-ink underline-offset-4 hover:underline"
              >
                See how they match, on Payouts
              </Link>
            )}
          </div>
        </div>
      </Card>
      {bad.length > 0 && (
        <Card aria-labelledby="bad-files-title">
          <h3 id="bad-files-title" className="font-semibold">Files that could not be used</h3>
          <ul className="mt-2 space-y-1.5 text-sm">
            {bad.map(({ name, reason }) => (
              <li key={name} className="wrap-anywhere"><span className="font-medium">{name}:</span> {reason}</li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

/** One answer for the reports that name no clear currency. Nothing of them is saved before it. */
function CurrencyForAll({ parts, suggested, onChoose }: {
  parts: Part[]; suggested: CurrencyCode | ""; onChoose: (code: CurrencyCode) => void;
}) {
  const id = useId();
  const [code, setCode] = useState<CurrencyCode | "">(suggested);
  const count = parts.length;
  return (
    <form
      className="mt-3 rounded-lg border border-status-estimated/50 bg-status-estimated/10 p-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (code) onChoose(code);
      }}
    >
      <label htmlFor={`${id}-code`} className="text-sm font-medium">
        {count === 1 ? "One report does" : `${formatCount(count)} reports do`} not name {count === 1 ? "its" : "their"} currency clearly. Which one is it?
      </label>
      <div className="mt-2 flex flex-wrap gap-2">
        <CurrencySelect id={`${id}-code`} value={code} onValueChange={setCode} className="sm:w-64" />
        <Button type="submit" variant="outline" disabled={!code}>
          {code ? `Read ${count === 1 ? "it" : "them"} in ${code}` : "Choose one first"}
        </Button>
      </div>
      {suggested && <p className="mt-1.5 text-xs text-muted-foreground">{suggested} is what the other reports name. It is a suggestion only.</p>}
    </form>
  );
}

/** Files of an upload that no report could take. */
export function unusable(found: Identification, names: (upload: Upload, id: string) => string) {
  return found.files.flatMap(({ file_id: id, reports, problem }) =>
    reports.length === 0 && problem && problem.code !== "unknown_report" ? [{ name: names(found.upload, id), reason: problem.detail }] : []);
}
