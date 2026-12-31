"use client";

import { TriangleAlert } from "lucide-react";
import { Card } from "@/components/shared/card";
import { InCurrency, Money, useCurrency } from "@/components/shared/money";
import { Segmented } from "@/components/shared/segmented";
import { StatusBadge } from "@/components/shared/status-badge";
import { CLASSIFICATION_LABEL } from "@/lib/analytics";
import type { DataStatus, DecisionReview, Rebuild, RebuildSide } from "@/lib/types";
import { formatCount } from "@/lib/uploads";
import { Table } from "./reading-report";

const PARTS = [["Converted", "converted"], ["Waiting for review", "waiting"], ["Decided by hand", "manual"]] as const;

/** The earlier reading of the same file next to the new one. */
export function RebuildCard({ rebuild, isDone }: { rebuild: Rebuild; isDone: boolean }) {
  const now = useCurrency();
  const { prior_currencies: before } = rebuild;
  const moved = before.some((code) => code !== now);
  /** Amounts of two currencies are no sum. */
  const isMixed = before.length > 1;
  const cell = (side: RebuildSide, part: (typeof PARTS)[number][1]) => (
    <>
      <span className="block">{formatCount(side[`${part}_rows`])}</span>
      <span className="block text-xs text-muted-foreground">
        {side === rebuild.prior && isMixed ? "In two currencies" : <Money value={side[`${part}_amount`]} />}
      </span>
    </>
  );
  return (
    <Card aria-labelledby="rebuild-title" className="min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="rebuild-title" className="font-semibold">{isDone ? "Rebuilt from the same file" : "This file was saved before"}</h3>
        <StatusBadge
          status={rebuild.changes_nothing ? "incomplete" : "complete"}
          label={rebuild.changes_nothing ? "Reads the same" : "Rebuild"}
        />
      </div>
      <p className="mt-1 mb-3 max-w-prose text-sm text-muted-foreground">
        {isDone
          ? "The new reading took the place of the earlier one, which stays in the history."
          : rebuild.changes_nothing
            ? "The app reads it exactly as before, so replacing it would change no figure."
            : "Saving puts this reading in the place of the earlier one, so nothing counts twice. The earlier one stays in the history."}
      </p>
      {moved && now && (
        <p className="mb-3 text-sm">
          <strong className="font-medium">The currency changes from {before.join(" and ")} to {now}.</strong> Nothing is converted, and an
          amount that was typed by hand in another currency is not carried over.
        </p>
      )}
      <Table
        caption="Before and after the rebuild" rows={[...PARTS]}
        columns={[
          { header: "Rows", cell: ([label]) => label },
          { header: "Before", cell: ([, part]) => <InCurrency code={before[0] ?? now}>{cell(rebuild.prior, part)}</InCurrency>, isNumber: true },
          { header: isDone ? "After" : "Now", cell: ([, part]) => cell(rebuild.rebuilt, part), isNumber: true },
        ]}
      />
    </Card>
  );
}

const FATE: Record<DecisionReview["fate"], { status: DataStatus; label: string }> = {
  kept: { status: "complete", label: "Kept" },
  no_longer_needed: { status: "matched", label: "The report now agrees" },
  conflict: { status: "discrepancy", label: "Conflict" },
  cannot_be_kept: { status: "estimated", label: "Cannot be kept" },
  unknown: { status: "incomplete", label: "Not known to this page" },
};

interface DecisionsCardProps {
  decisions: DecisionReview[];
  /** Ids of the conflicts in which the new reading was chosen. */
  useReport: ReadonlySet<string>;
  /** Missing once it is saved. */
  onChoose?: (id: string, useReport: boolean) => void;
}

/** What becomes of earlier decisions. Conflicts come first, and the person chooses. */
export function DecisionsCard({ decisions, useReport, onChoose }: DecisionsCardProps) {
  if (decisions.length === 0) return null;
  const urgent = { conflict: 0, cannot_be_kept: 1, unknown: 2, no_longer_needed: 3, kept: 4 };
  const sorted = decisions.toSorted((a, b) => urgent[a.fate] - urgent[b.fate]);
  const conflicts = decisions.filter(({ fate }) => fate === "conflict").length;
  return (
    <Card aria-labelledby="decisions-title" className={conflicts > 0 ? "min-w-0 border-status-discrepancy/50" : "min-w-0"}>
      <h3 id="decisions-title" className="flex items-center gap-2 font-semibold">
        {conflicts > 0 && <TriangleAlert className="size-4 shrink-0 text-status-discrepancy" aria-hidden />}
        Earlier decisions by hand
      </h3>
      <p className="mt-1 max-w-prose text-sm text-muted-foreground">
        {onChoose && conflicts > 0
          ? "The app now reads some rows differently from what a member decided. The decision stays unless you choose the report."
          : "Decisions about held rows are kept when a report is read again."}
      </p>
      <ul className="mt-3 max-h-96 divide-y overflow-y-auto border-t">
        {sorted.map((item) => (
          <li key={item.decision_id} className="space-y-2 py-3 text-sm">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="font-medium wrap-anywhere">{item.label ?? "No label"}</p>
                <p className="num text-xs wrap-anywhere text-muted-foreground">
                  Statement {item.statement_ref}, row {item.row_number}{item.order_ref && `, order ${item.order_ref}`}
                </p>
              </div>
              <StatusBadge {...FATE[item.fate]} />
            </div>
            <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1">
              <dt className="text-muted-foreground">By hand</dt>
              <dd>
                {item.classification === "left_out" ? "Left out" : CLASSIFICATION_LABEL[item.classification]}, <Money value={item.amount} />
                {item.kind === "adjustment" && " typed in"}
              </dd>
              {(item.report.length > 0 || item.fate === "cannot_be_kept") && (
                <>
                  <dt className="text-muted-foreground">Report</dt>
                  <dd>
                    {item.report.length === 0
                      ? "The row is no longer there, or can no longer be told apart. The decision will not count."
                      : item.report.map((line, index) => (
                        <span key={index} className="block">
                          {line.classification === null ? "Still held" : CLASSIFICATION_LABEL[line.classification]}, <Money value={line.amount} />
                        </span>
                      ))}
                  </dd>
                </>
              )}
            </dl>
            {item.fate === "conflict" && (onChoose
              ? (
                <Segmented
                  label={`Which counts for row ${item.row_number}`} value={useReport.has(item.decision_id) ? "report" : "mine"}
                  onValueChange={(value) => onChoose(item.decision_id, value === "report")}
                  options={[{ value: "mine", label: "Keep the decision" }, { value: "report", label: "Use the report" }]}
                />
              )
              : <p className="text-muted-foreground">{item.follows_report ? "The report was chosen." : "The decision was kept."}</p>)}
          </li>
        ))}
      </ul>
    </Card>
  );
}
