"use client";

import { useId, useState } from "react";
import {
  Area, CartesianGrid, ComposedChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { AXIS_TICK } from "@/components/analytics/chart-parts";
import { Card } from "@/components/shared/card";
import { Range } from "@/components/shared/figure";
import { InfoTip } from "@/components/shared/info-tip";
import { Segmented } from "@/components/shared/segmented";
import { StatusBadge } from "@/components/shared/status-badge";
import { formatFilsTick } from "@/lib/analytics";
import { Currency } from "@/components/shared/money";
import { toPlotFils } from "@/lib/money";
import { formatDay, formatPeriod } from "@/lib/period";
import type { OverviewPoint } from "@/lib/types";
import { cn } from "@/lib/utils";

const SERIES = [
  { key: "sales", label: "Net sales", color: "var(--chart-sales)", dash: undefined },
  { key: "marketplace_costs", label: "Marketplace costs", color: "var(--chart-costs)", dash: "5 4" },
  { key: "contribution", label: "Contribution", color: "var(--chart-contribution)", dash: undefined },
] as const;
type SeriesKey = (typeof SERIES)[number]["key"];
const VIEWS = [{ value: "chart", label: "Chart" }, { value: "table", label: "Table" }] as const;

/** The numbers place the marks. Every amount on screen comes from `point`. */
interface Row {
  point: OverviewPoint;
  axis: string;
  plot: Record<SeriesKey, [number, number]>;
}

const isRange = (point: OverviewPoint) => SERIES.some(({ key }) => point[key].lowest !== point[key].highest);

export default function PerformanceChart({ points, areMonths }: { points: OverviewPoint[]; areMonths: boolean }) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const [hidden, setHidden] = useState<SeriesKey[]>([]);
  const id = useId();
  const shown = SERIES.filter(({ key }) => !hidden.includes(key));
  const rows: Row[] = points.map((point) => {
    const ends = (key: SeriesKey): [number, number] => [toPlotFils(point[key].lowest), toPlotFils(point[key].highest)];
    return {
      point, axis: formatDay(point.to),
      plot: { sales: ends("sales"), marketplace_costs: ends("marketplace_costs"), contribution: ends("contribution") },
    };
  });
  const hasTrend = rows.length > 1;

  function toggle(key: SeriesKey) {
    if (hidden.includes(key)) setHidden(hidden.filter((other) => other !== key));
    else if (shown.length > 1) setHidden([...hidden, key]);
  }

  return (
    <Card aria-labelledby={`${id}-title`} className="flex min-w-0 flex-col">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id={`${id}-title`} className="font-semibold">Sales, Marketplace Costs and Contribution</h2>
          <p className="text-xs text-muted-foreground">
            <Currency /> without VAT, by {areMonths ? "month" : "day"} on which statements ended
          </p>
        </div>
        <div className="flex items-center gap-2">
          {points.some(isRange) && (
            <InfoTip about="the bands in this chart">
              <p>A band runs from the lowest to the highest possible figure, where a report does not state the VAT.</p>
            </InfoTip>
          )}
          {hasTrend && <Segmented label="Chart view" value={view} onValueChange={setView} options={VIEWS} />}
        </div>
      </div>

      <div role="group" aria-label="Series to show" className="mt-3 flex flex-wrap gap-1.5">
        {SERIES.map(({ key, label, color, dash }) => {
          const on = !hidden.includes(key);
          const only = on && shown.length === 1;
          return (
            <button
              key={key} type="button" aria-pressed={on} aria-disabled={only} onClick={() => toggle(key)}
              title={only ? "At least one series stays on" : undefined}
              className={cn(
                "inline-flex h-7 items-center gap-1.5 rounded-md border px-2 text-xs font-medium hover:bg-subtle",
                !on && "border-dashed text-muted-foreground line-through",
              )}
            >
              <svg width="16" height="8" aria-hidden className={cn(!on && "opacity-40")}>
                <line x1="0" y1="4" x2="16" y2="4" stroke={color} strokeWidth="3" strokeDasharray={dash} />
              </svg>
              {label}
            </button>
          );
        })}
      </div>

      {view === "table" || !hasTrend ? (
        <>
          <PointsTable points={points} shown={shown.map(({ key, label }) => ({ key, label }))} />
          {!hasTrend && (
            <p className="mt-3 text-xs text-muted-foreground">
              Statements ended on one {areMonths ? "month" : "day"} only. The chart starts with the second.
            </p>
          )}
        </>
      ) : (
        <div className="mt-4 min-h-72 flex-1">
          <ResponsiveContainer width="100%" height="100%" minHeight={288}>
            <ComposedChart
              data={rows} margin={{ top: 12, right: 4, bottom: 0, left: 0 }}
              title="Net sales, marketplace costs and contribution. The Table view lists every figure."
            >
              <CartesianGrid vertical={false} stroke="var(--border)" strokeOpacity={0.7} />
              <XAxis dataKey="axis" tickLine={false} axisLine={false} minTickGap={36} tickMargin={12} height={32} tick={AXIS_TICK} padding={{ left: 20, right: 20 }} />
              <YAxis width={54} tickCount={5} tickMargin={8} tickLine={false} axisLine={false} tickFormatter={formatFilsTick} tick={AXIS_TICK} />
              <ReferenceLine y={0} stroke="var(--input)" />
              <Tooltip
                isAnimationActive={false} cursor={{ stroke: "var(--muted-foreground)", strokeWidth: 1 }}
                content={({ active, payload }) => {
                  const point = active ? (payload?.[0]?.payload as Row | undefined)?.point : undefined;
                  return point ? <PointTip point={point} keys={shown} /> : null;
                }}
              />
              {shown.map(({ key, label, color, dash }) => (
                <Area
                  key={key} dataKey={`plot.${key}`} name={label} type="linear" stroke={color} strokeWidth={2}
                  strokeDasharray={dash} fill={color} fillOpacity={0.28} isAnimationActive={false}
                  dot={false} activeDot={{ r: 4, stroke: "var(--card)", strokeWidth: 2 }}
                />
              ))}
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </Card>
  );
}

function PointsTable({ points, shown }: { points: OverviewPoint[]; shown: { key: SeriesKey; label: string }[] }) {
  return (
    <div className="mt-4 stack-rows max-h-72 overflow-auto rounded-lg border [&_tr]:@max-xl:px-3" tabIndex={0} role="region" aria-label="Figures by statement date">
      <table role="table" className="w-full text-sm">
        <caption className="sr-only">Figures by statement date in <Currency /></caption>
        <thead role="rowgroup" className="sticky top-0 bg-subtle text-xs">
          <tr role="row">
            <th role="columnheader" scope="col" className="px-3 py-2 text-left font-medium">Ended</th>
            {shown.map(({ key, label }) => (
              <th key={key} role="columnheader" scope="col" className="px-3 py-2 text-right font-medium">{label}</th>
            ))}
          </tr>
        </thead>
        <tbody role="rowgroup" className="divide-y">
          {points.map((point) => (
            <tr key={point.from} role="row" className="hover:bg-subtle">
              <th role="rowheader" scope="row" className="num px-3 py-2 text-left align-top font-normal whitespace-nowrap">{formatPeriod(point)}</th>
              {shown.map(({ key, label }) => (
                <td key={key} role="cell" data-label={label} className="px-3 py-2 text-right align-top">
                  <span><Range value={point[key]} currency={false} /></span>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PointTip({ point, keys }: { point: OverviewPoint; keys: readonly (typeof SERIES)[number][] }) {
  return (
    <div className="rounded-lg border bg-popover px-3 py-2.5 text-xs shadow-lg">
      <p className="num mb-1.5 font-medium">{formatPeriod(point)}</p>
      <dl className="grid grid-cols-[auto_auto] gap-x-4 gap-y-1">
        {keys.map(({ key, label, color }) => (
          <div key={key} className="contents">
            <dt className="flex items-center gap-1.5 text-muted-foreground">
              <span className="size-2 rounded-[2px]" style={{ background: color }} aria-hidden /> {label}
            </dt>
            <dd className="text-right"><Range value={point[key]} /></dd>
          </div>
        ))}
      </dl>
      <div className="mt-2"><StatusBadge status={point.status} /></div>
    </div>
  );
}
