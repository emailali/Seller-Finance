import { useId } from "react";
import { Card } from "@/components/shared/card";
import { formatCount, rowsText, statementKey, statementName } from "@/lib/analytics";
import { formatDate } from "@/lib/period";
import type { Analytics, AnalyticsStatement } from "@/lib/types";
import { REPORT } from "@/lib/uploads";
import { cn } from "@/lib/utils";
import { Legend } from "./chart-parts";

const CONVERTED = "var(--chart-contribution)";
const HELD = "var(--status-estimated)";
const SHOWN = 8;

interface DataHealthProps {
  data: Analytics;
  picked: string | null;
  onPick: (key: string) => void;
}

export function DataHealth({ data, picked, onPick }: DataHealthProps) {
  const id = useId();
  const { rows: held, rows_read: read } = data.figures.held;
  // Held rows are the ones to act on, so they come first.
  const rows = data.statements.toSorted((a, b) => b.held_rows - a.held_rows).slice(0, SHOWN);
  const [only] = rows;
  return (
    <Card aria-labelledby={`${id}-title`} className="flex min-w-0 flex-col">
      <h2 id={`${id}-title`} className="font-semibold">Data Health</h2>
      {read === 0 ? (
        <p className="mt-3 grid flex-1 place-items-center rounded-lg border border-dashed px-6 py-8 text-center text-sm text-muted-foreground">
          No rows were read in this range, so there is nothing to review.
        </p>
      ) : (
        <>
          <p className="text-xs text-muted-foreground">
            {held === 0
              ? <>All <span className="num">{rowsText(read)}</span> converted. Nothing is held.</>
              : <><span className="num">{formatCount(read - held)}</span> of <span className="num">{rowsText(read)}</span> converted, <span className="num">{formatCount(held)}</span> held for review.</>}
          </p>
          <Split converted={read - held} held={held} className="mt-4 h-2" />
          <div className="mt-2.5">
            <Legend items={[{ label: "Converted", color: CONVERTED }, { label: "Held for review", color: HELD }]} />
          </div>
          {data.statements_total === 1 && only ? <Only row={only} /> : (
            <ul className="mt-4 divide-y border-t">
              {rows.map((row) => <Line key={statementKey(row)} row={row} isPicked={statementKey(row) === picked} onPick={onPick} />)}
            </ul>
          )}
          {data.statements_total > rows.length && (
            <p className="mt-auto pt-2 text-xs text-muted-foreground">
              The {rows.length} with the most held rows, of <span className="num">{formatCount(data.statements_total)}</span>.
            </p>
          )}
        </>
      )}
    </Card>
  );
}

function Line({ row, isPicked, onPick }: { row: AnalyticsStatement; isPicked: boolean; onPick: (key: string) => void }) {
  return (
    <li>
      <button
        type="button" aria-pressed={isPicked} onClick={() => onPick(statementKey(row))}
        title={`${REPORT[row.report_type].title}: ${rowsText(row.converted_rows)} converted, ${formatCount(row.held_rows)} held`}
        className={cn(
          "-mx-2 grid w-[calc(100%+1rem)] grid-cols-[minmax(0,1fr)_minmax(3rem,5.5rem)_4rem] items-center gap-3 rounded-md px-2 py-2 text-left text-xs hover:bg-subtle",
          isPicked && "bg-primary-tint",
        )}
      >
        <span className="flex min-w-0 items-baseline gap-2">
          <span className="num truncate font-medium">{statementName(row)}</span>
          <span className="shrink-0 text-[0.6875rem] text-muted-foreground max-sm:hidden">{formatDate(row.ended_on)}</span>
        </span>
        <Split converted={row.converted_rows} held={row.held_rows} className="h-1" />
        <span className={cn("num text-right", row.held_rows > 0 ? "text-status-estimated-ink" : "text-muted-foreground")}>
          {formatCount(row.held_rows)} held
        </span>
      </button>
    </li>
  );
}

/** One statement has nothing to be compared with, so it gets its facts and not a list of one bar. */
function Only({ row }: { row: AnalyticsStatement }) {
  return (
    <dl className="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5 border-t pt-3 text-xs [&>dd]:text-right [&>dt]:text-muted-foreground">
      <dt>Only statement</dt><dd className="num font-medium break-all">{statementName(row)}</dd>
      <dt>Report</dt><dd>{REPORT[row.report_type].title}</dd>
      <dt>Ended</dt><dd className="num">{formatDate(row.ended_on)}</dd>
    </dl>
  );
}

/** The counts stand beside it as text. A held part stays wide enough to be seen. */
function Split({ converted, held, className }: { converted: number; held: number; className?: string }) {
  return (
    <span aria-hidden className={cn("flex w-full gap-0.5 overflow-hidden rounded-full bg-subtle", className)}>
      {converted > 0 && <span className="min-w-1" style={{ flex: `${converted} 1 0`, background: CONVERTED }} />}
      {held > 0 && <span className="min-w-1" style={{ flex: `${held} 1 0`, background: HELD }} />}
    </span>
  );
}
