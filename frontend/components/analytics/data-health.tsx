"use client";

import { useId } from "react";
import { Card } from "@/components/shared/card";
import { formatCount, rowsText, statementKey, statementName } from "@/lib/analytics";
import { formatDate } from "@/lib/period";
import type { Analytics } from "@/lib/types";
import { REPORT } from "@/lib/uploads";
import { cn } from "@/lib/utils";
import { BarList } from "./bar-list";
import { Legend, Tip } from "./chart-parts";

const CONVERTED = "var(--chart-contribution)";
const HELD = "var(--status-estimated)";
const SHOWN = 7;

interface DataHealthProps {
  data: Analytics;
  picked: string | null;
  onPick: (key: string) => void;
}


export function DataHealth({ data, picked, onPick }: DataHealthProps) {
  const id = useId();
  // Held rows are the ones to act on, so they come first.
  const sorted = data.statements.toSorted((a, b) => b.held_rows - a.held_rows);
  const rows = sorted.slice(0, SHOWN).map((row) => ({
    key: statementKey(row), label: statementName(row), sub: formatDate(row.ended_on),
    parts: { converted: row.converted_rows, held: row.held_rows },
    figure: (
      <span className={cn("num", row.held_rows > 0 ? "text-status-estimated-ink" : "text-muted-foreground")}>
        {formatCount(row.held_rows)} held
      </span>
    ),
    tip: (
      <Tip
        title={statementName(row)}
        lines={[
          { label: "Report", text: REPORT[row.report_type].title },
          { label: "Converted", color: CONVERTED, text: rowsText(row.converted_rows) },
          { label: "Held for review", color: HELD, text: rowsText(row.held_rows) },
        ]}
      />
    ),
  }));
  return (
    <Card aria-labelledby={`${id}-title`} className="min-w-0">
      <h2 id={`${id}-title`} className="font-semibold">Data Health</h2>
      <p className="text-xs text-muted-foreground">Share of rows converted and held, by statement. Pick one to find it in the table.</p>
      <div className="my-3">
        <Legend items={[{ label: "Converted", color: CONVERTED }, { label: "Held for review", color: HELD }]} />
      </div>
      <BarList
        rows={rows} parts={[{ key: "converted", color: CONVERTED }, { key: "held", color: HELD }]} isShare
        picked={picked} onPick={onPick} title="Rows converted and held by statement. The numbers are also in the table below."
      />
      {data.statements_total > rows.length && (
        <p className="mt-2 text-xs text-muted-foreground">
          The {rows.length} with the most held rows, of <span className="num">{formatCount(data.statements_total)}</span>.
        </p>
      )}
    </Card>
  );
}
