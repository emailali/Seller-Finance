"use client";

import { useId, useState } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { AXIS_TICK, Legend, Tip } from "@/components/analytics/chart-parts";
import { Card } from "@/components/shared/card";
import { Currency, Money } from "@/components/shared/money";
import { Segmented } from "@/components/shared/segmented";
import { DEDUCTION_LABEL, formatFilsTick, formatPercent, isZero } from "@/lib/analytics";
import { sumAmounts, toPlotFils } from "@/lib/money";
import { formatDay, formatPeriod } from "@/lib/period";
import type { DeductionKey, FeesPage } from "@/lib/types";

const FEES = "var(--chart-costs)";
const REFUNDS = "var(--status-incomplete)";
const VIEWS = [{ value: "chart", label: "Chart" }, { value: "table", label: "Table" }] as const;

type Point = FeesPage["points"][number];
const feesOf = (point: Point) => sumAmounts(Object.values(point.groups));

export function FeeTrend({ points, areMonths }: { points: Point[]; areMonths: boolean }) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const id = useId();
  const rows = points.map((point) => ({
    point, axis: formatDay(point.to), fees: toPlotFils(feesOf(point)), refunds: toPlotFils(point.refunds),
  }));
  return (
    <Card aria-labelledby={`${id}-title`} className="min-w-0">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id={`${id}-title`} className="font-semibold">Fees and Refunds over Time</h2>
          <p className="text-xs text-muted-foreground"><Currency /> by {areMonths ? "month" : "day"} on which statements ended</p>
        </div>
        <Segmented label="Fee trend view" value={view} onValueChange={setView} options={VIEWS} />
      </div>
      {view === "chart" ? (
        <>
          <div className="mt-3"><Legend items={[{ label: "Fees", color: FEES }, { label: "Refunds", color: REFUNDS }]} /></div>
          <div className="mt-4 h-60">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={rows} margin={{ top: 8, right: 4, bottom: 0, left: 0 }} barGap={2} maxBarSize={32}
                title="Fees and refunds. The Table view lists every figure."
              >
                <defs>
                  {([["fees", FEES], ["refunds", REFUNDS]] as const).map(([name, color]) => (
                    <linearGradient key={name} id={`${id}-${name}`} x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor={color} />
                      <stop offset="100%" stopColor={color} stopOpacity={0.55} />
                    </linearGradient>
                  ))}
                </defs>
                <CartesianGrid vertical={false} stroke="var(--border)" strokeOpacity={0.7} />
                <XAxis dataKey="axis" tickLine={false} axisLine={false} minTickGap={36} tickMargin={12} height={32} tick={AXIS_TICK} />
                <YAxis width={48} tickCount={5} tickMargin={8} tickLine={false} axisLine={false} tickFormatter={formatFilsTick} tick={AXIS_TICK} />
                <ReferenceLine y={0} stroke="var(--input)" />
                <Tooltip
                  isAnimationActive={false} cursor={{ fill: "var(--subtle)" }}
                  content={({ active, payload }) => {
                    const point = active ? (payload?.[0]?.payload as (typeof rows)[number] | undefined)?.point : undefined;
                    return point ? <PointTip point={point} /> : null;
                  }}
                />
                {(["fees", "refunds"] as const).map((name) => (
                  <Bar key={name} dataKey={name} fill={`url(#${id}-${name})`} radius={[4, 4, 0, 0]} isAnimationActive={false} />
                ))}
              </BarChart>
            </ResponsiveContainer>
          </div>
        </>
      ) : (
        <div className="mt-4 max-h-72 overflow-auto rounded-lg border" tabIndex={0} role="region" aria-label="Fees by date">
          <table className="w-full text-sm max-[22rem]:text-xs">
            <caption className="sr-only">Fees and refunds by date, in <Currency /></caption>
            <thead className="sticky top-0 bg-subtle text-xs">
              <tr>
                {["Ended", "Fees", "Of sales", "Refunds"].map((name, place) => (
                  <th key={name} scope="col" className={`px-3 py-2 font-medium max-sm:px-2 ${place ? "text-right" : "text-left"}`}>{name}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y">
              {points.map((point) => (
                <tr key={point.from}>
                  <th scope="row" className="num px-3 py-2 text-left font-normal max-sm:px-2 max-sm:text-xs">{formatPeriod(point)}</th>
                  <td className="px-3 py-2 text-right max-sm:px-2"><Money value={feesOf(point)} currency={false} /></td>
                  <td className="num px-3 py-2 text-right max-sm:px-2">{point.percent_of_sales ? formatPercent(point.percent_of_sales) : "None"}</td>
                  <td className="px-3 py-2 text-right max-sm:px-2"><Money value={point.refunds} currency={false} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function PointTip({ point }: { point: Point }) {
  const groups = Object.entries(point.groups) as [DeductionKey, string][];
  return (
    <Tip
      title={formatPeriod(point)}
      lines={[
        { label: "Fees", color: FEES, amount: feesOf(point) },
        ...groups.filter(([, value]) => !isZero(value)).map(([key, value]) => ({ label: DEDUCTION_LABEL[key], amount: value })),
        ...(point.percent_of_sales ? [{ label: "Fees, of gross sales", text: formatPercent(point.percent_of_sales) }] : []),
        { label: "Refunds", color: REFUNDS, amount: point.refunds },
      ]}
    />
  );
}
