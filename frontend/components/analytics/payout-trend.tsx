"use client";

import { useId, useState } from "react";
import {
  Area, CartesianGrid, ComposedChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { Card } from "@/components/shared/card";
import { Money } from "@/components/shared/money";
import { Segmented } from "@/components/shared/segmented";
import { StatusBadge } from "@/components/shared/status-badge";
import { formatFilsTick, warnings } from "@/lib/analytics";
import { toPlotFils } from "@/lib/money";
import { formatDay, formatPeriod } from "@/lib/period";
import type { AnalyticsPoint } from "@/lib/types";
import { cn } from "@/lib/utils";
import { AXIS_TICK, Legend, Tip } from "./chart-parts";

const GROSS = "var(--chart-sales)";
const NET = "var(--chart-contribution)";
const VIEWS = [{ value: "chart", label: "Chart" }, { value: "table", label: "Table" }] as const;

export interface PointsProps {
  points: AnalyticsPoint[];
  areMonths: boolean;
  /** The first day of the point that the page is narrowed to. */
  picked: string | null;
  onPick: (point: AnalyticsPoint) => void;
}

interface Row {
  point: AnalyticsPoint;
  axis: string;
  gross: number;
  net: number;
}

/** Hollow in the colour of the problem, so a period with held rows never looks like a confirmed one. */
function Marker({ cx, cy, payload, picked, color }: {
  cx?: number; cy?: number; payload?: Row; picked: string | null; color: string;
}) {
  if (cx === undefined || cy === undefined || !payload) return null;
  const [problem] = warnings(payload.point);
  return (
    <circle
      cx={cx} cy={cy} r={payload.point.from === picked ? 6 : 4} strokeWidth={2}
      fill={problem ? "var(--card)" : color} stroke={problem ? `var(--status-${problem.status})` : color}
    />
  );
}

export function PayoutTrend({ points, areMonths, picked, onPick }: PointsProps) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const id = useId();
  // Orders and rows without a statement have no payout. As zeros they would look like a collapse.
  const rows: Row[] = points.filter((point) => point.statements > 0).map((point) => ({
    point, axis: formatDay(point.to), gross: toPlotFils(point.gross_sales), net: toPlotFils(point.net_payout),
  }));
  return (
    <Card aria-labelledby={`${id}-title`} className="flex min-w-0 flex-col">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id={`${id}-title`} className="font-semibold">Gross Sales and Net Payout</h2>
          <p className="text-xs text-muted-foreground">
            AED by {areMonths ? "month" : "day"} on which statements ended. Pick a point to see only that {areMonths ? "month" : "day"}.
          </p>
        </div>
        <Segmented label="Trend view" value={view} onValueChange={setView} options={VIEWS} />
      </div>
      {view === "table" ? <PointsTable points={points} picked={picked} onPick={onPick} /> : (
        <>
          <div className="mt-3">
            <Legend
              items={[
                { label: "Gross sales", color: GROSS }, { label: "Net payout", color: NET },
                { label: "Hollow: rows held, no match or no check", color: "var(--muted-foreground)", hollow: true },
              ]}
            />
          </div>
          <div className="mt-3 h-72 cursor-pointer xl:h-auto xl:min-h-72 xl:flex-1">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart
                data={rows} margin={{ top: 10, right: 12, bottom: 0, left: 0 }}
                title="Gross sales and net payout. The Table view lists every figure and can be used with the keyboard."
                onClick={({ activeTooltipIndex }) => {
                  const row = rows[Number(activeTooltipIndex ?? NaN)];
                  if (row) onPick(row.point);
                }}
              >
                <defs>
                  {[["gross", GROSS, 0.22], ["net", NET, 0.34]].map(([name, color, opacity]) => (
                    <linearGradient key={name} id={`${id}-${name}`} x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor={String(color)} stopOpacity={opacity} />
                      <stop offset="100%" stopColor={String(color)} stopOpacity={0} />
                    </linearGradient>
                  ))}
                </defs>
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="axis" tickLine={false} axisLine={false} minTickGap={28} tickMargin={8} tick={AXIS_TICK} padding={{ left: 12, right: 12 }} />
                <YAxis width={48} tickLine={false} axisLine={false} tickFormatter={formatFilsTick} tick={AXIS_TICK} />
                <ReferenceLine y={0} stroke="var(--input)" />
                <Tooltip
                  isAnimationActive={false} cursor={{ stroke: "var(--muted-foreground)", strokeWidth: 1 }}
                  content={({ active, payload }) => {
                    const point = active ? (payload?.[0]?.payload as Row | undefined)?.point : undefined;
                    return point ? <PointTip point={point} /> : null;
                  }}
                />
                {([["gross", GROSS], ["net", NET]] as const).map(([name, color]) => (
                  <Area
                    key={name} dataKey={name} type="monotone" stroke={color} strokeWidth={2} fill={`url(#${id}-${name})`}
                    dot={<Marker picked={picked} color={color} />} isAnimationActive={false}
                    activeDot={{ r: 5, stroke: "var(--card)", strokeWidth: 2 }}
                  />
                ))}
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </>
      )}
    </Card>
  );
}

function PointTip({ point }: { point: AnalyticsPoint }) {
  return (
    <Tip
      title={formatPeriod(point)} badges={warnings(point)}
      lines={[
        { label: "Gross sales", color: GROSS, amount: point.gross_sales },
        { label: "Net payout", color: NET, amount: point.net_payout },
        ...(point.held_rows > 0 ? [{ label: "Held, not included", amount: point.held_amount }] : []),
      ]}
    />
  );
}

/** Every figure of the trend, the VAT chart and the small lines, for the eye and for the keyboard. */
function PointsTable({ points, picked, onPick }: Omit<PointsProps, "areMonths">) {
  return (
    <div className="mt-4 h-[21rem] overflow-auto rounded-lg border" tabIndex={0} role="region" aria-label="Figures by date">
      <table className="w-full text-sm">
        <caption className="sr-only">Figures by date, in AED</caption>
        <thead className="sticky top-0 z-10 bg-subtle text-xs">
          <tr>
            {["Ended", "Gross sales", "Net payout", "Held", "VAT on sales", "VAT in fees", "State"].map((name, index) => (
              <th key={name} scope="col" className={cn("px-3 py-2 font-medium whitespace-nowrap", index > 0 && index < 6 ? "text-right" : "text-left")}>{name}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y">
          {points.map((point) => {
            const problems = warnings(point);
            return (
              <tr key={point.from} className={cn("hover:bg-subtle", point.from === picked && "bg-primary-tint")}>
                <th scope="row" className="px-3 py-2 text-left font-normal whitespace-nowrap">
                  <button
                    type="button" aria-pressed={point.from === picked} onClick={() => onPick(point)}
                    className="num rounded-sm underline decoration-border underline-offset-4 hover:decoration-current"
                  >
                    {formatPeriod(point)}
                  </button>
                </th>
                {[point.gross_sales, point.net_payout, point.held_amount, point.vat_on_sales, point.vat_on_fees].map((value, index) => (
                  <td key={index} className="px-3 py-2 text-right"><Money value={value} currency={false} /></td>
                ))}
                <td className="px-3 py-2">
                  <div className="flex gap-1">
                    {problems.map((problem) => <StatusBadge key={problem.label} {...problem} />)}
                    {problems.length === 0 && (point.statements > 0
                      ? <StatusBadge status="matched" label="Matches" />
                      : <span className="text-xs text-muted-foreground">No statement</span>)}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
