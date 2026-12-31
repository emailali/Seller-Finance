"use client";

import { useId, useState } from "react";
import {
  Area, Bar, CartesianGrid, Cell, ComposedChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { Card } from "@/components/shared/card";
import { InfoTip } from "@/components/shared/info-tip";
import { Currency, Money } from "@/components/shared/money";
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
  const unit = areMonths ? "month" : "day";
  // One date has no trend. Two columns can be compared, where two lone dots cannot.
  const isSingle = rows.length === 1;
  return (
    <Card aria-labelledby={`${id}-title`} className="flex min-w-0 flex-col">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id={`${id}-title`} className="font-semibold">Gross Sales and Net Payout</h2>
          <p className="text-xs text-muted-foreground">
            <Currency /> by {unit} on which statements ended
          </p>
        </div>
        <div className="flex items-center gap-3">
          <InfoTip about="the trend">
            <p>Pick a point to see only that {unit}.</p>
            <p>
              A hollow point has held rows, a total that does not match, or no total to check against. Held rows are in
              neither line.
            </p>
          </InfoTip>
          <Segmented label="Trend view" value={view} onValueChange={setView} options={VIEWS} />
        </div>
      </div>
      {view === "table" ? <PointsTable points={points} picked={picked} onPick={onPick} /> : rows.length === 0 ? (
        <p className="mt-4 grid min-h-60 flex-1 place-items-center rounded-lg border border-dashed px-6 text-center text-sm text-muted-foreground">
          No row in this range belongs to a statement, so there is no payout to draw.
        </p>
      ) : (
        <>
          <div className="mt-3">
            <Legend
              items={[
                { label: "Gross sales", color: GROSS }, { label: "Net payout", color: NET },
                { label: "Hollow: needs review", color: "var(--muted-foreground)", hollow: true },
              ]}
            />
          </div>
          <div className="mt-4 h-72 cursor-pointer xl:h-auto xl:min-h-72 xl:flex-1">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart
                data={rows} margin={{ top: 12, right: 4, bottom: 0, left: 0 }} barGap={12}
                title="Gross sales and net payout. The Table view lists every figure and can be used with the keyboard."
                onClick={({ activeTooltipIndex }) => {
                  const row = rows[Number(activeTooltipIndex ?? NaN)];
                  if (row) onPick(row.point);
                }}
              >
                <defs>
                  {([["gross", GROSS, 0.28], ["net", NET, 0.42]] as const).map(([name, color, opacity]) => (
                    <linearGradient key={name} id={`${id}-${name}`} x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor={color} stopOpacity={isSingle ? 0.95 : opacity} />
                      <stop offset="55%" stopColor={color} stopOpacity={isSingle ? 0.7 : opacity / 3} />
                      <stop offset="100%" stopColor={color} stopOpacity={isSingle ? 0.4 : 0} />
                    </linearGradient>
                  ))}
                </defs>
                <CartesianGrid vertical={false} stroke="var(--border)" strokeOpacity={0.7} />
                <XAxis dataKey="axis" tickLine={false} axisLine={false} minTickGap={36} tickMargin={12} height={32} tick={AXIS_TICK} padding={{ left: 20, right: 20 }} />
                <YAxis width={44} tickCount={5} tickMargin={8} tickLine={false} axisLine={false} tickFormatter={formatFilsTick} tick={AXIS_TICK} />
                <ReferenceLine y={0} stroke="var(--input)" />
                <Tooltip
                  isAnimationActive={false} cursor={{ stroke: "var(--muted-foreground)", strokeWidth: 1 }}
                  content={({ active, payload }) => {
                    const point = active ? (payload?.[0]?.payload as Row | undefined)?.point : undefined;
                    return point ? <PointTip point={point} /> : null;
                  }}
                />
                {([["gross", GROSS], ["net", NET]] as const).map(([name, color]) => (isSingle ? (
                  <Bar key={name} dataKey={name} maxBarSize={56} radius={[4, 4, 0, 0]} isAnimationActive={false}>
                    {rows.map((row) => {
                      const [problem] = warnings(row.point);
                      return (
                        <Cell
                          key={row.axis} fill={`url(#${id}-${name})`} fillOpacity={problem ? 0.35 : 1}
                          stroke={problem ? color : "none"} strokeWidth={1.5}
                        />
                      );
                    })}
                  </Bar>
                ) : (
                  <Area
                    key={name} dataKey={name} type="monotone" stroke={color} strokeWidth={name === "net" ? 2.5 : 2} fill={`url(#${id}-${name})`}
                    dot={<Marker picked={picked} color={color} />} isAnimationActive={false}
                    activeDot={{ r: 5, stroke: "var(--card)", strokeWidth: 2 }}
                  />
                )))}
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

const AMOUNTS = ["Gross sales", "Net payout", "Held", "VAT on sales", "VAT in fees"];

/** Every figure of the trend, the VAT chart and the small lines, for the eye and for the keyboard. */
function PointsTable({ points, picked, onPick }: Omit<PointsProps, "areMonths">) {
  return (
    <div className="mt-4 stack-rows h-[21rem] overflow-auto rounded-lg border [&_tr]:@max-xl:px-3" tabIndex={0} role="region" aria-label="Figures by date">
      <table role="table" className="w-full text-sm">
        <caption className="sr-only">Figures by date, in <Currency /></caption>
        <thead role="rowgroup" className="sticky top-0 z-10 bg-subtle text-xs">
          <tr role="row">
            {["Ended", ...AMOUNTS, "State"].map((name, index) => (
              <th key={name} role="columnheader" scope="col" className={cn("px-3 py-2 font-medium whitespace-nowrap", index > 0 && index < 6 ? "text-right" : "text-left")}>{name}</th>
            ))}
          </tr>
        </thead>
        <tbody role="rowgroup" className="divide-y">
          {points.map((point) => {
            const problems = warnings(point);
            return (
              <tr key={point.from} role="row" className={cn("hover:bg-subtle", point.from === picked && "bg-primary-tint")}>
                <th role="rowheader" scope="row" className="px-3 py-2 text-left font-normal whitespace-nowrap">
                  <button
                    type="button" aria-pressed={point.from === picked} onClick={() => onPick(point)}
                    className="num rounded-sm underline decoration-border underline-offset-4 hover:decoration-current"
                  >
                    {formatPeriod(point)}
                  </button>
                </th>
                {[point.gross_sales, point.net_payout, point.held_amount, point.vat_on_sales, point.vat_on_fees].map((value, index) => (
                  <td key={index} role="cell" data-label={AMOUNTS[index]} className="px-3 py-2 text-right"><Money value={value} currency={false} /></td>
                ))}
                <td role="cell" data-label="State" className="px-3 py-2">
                  <div className="flex flex-wrap justify-end gap-1 @xl:flex-nowrap @xl:justify-start">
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
