"use client";

import { motion } from "framer-motion";
import { useMemo, useState } from "react";
import {
  Area, Bar, CartesianGrid, ComposedChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { Card } from "@/components/shared/card";
import { Money } from "@/components/shared/money";
import { Segmented } from "@/components/shared/segmented";
import { sumAmounts, toPlotValue, type DecimalString } from "@/lib/money";
import { formatDay, formatPeriod } from "@/lib/period";
import type { SeriesPoint } from "@/lib/types";
import { cn } from "@/lib/utils";

const SERIES = [
  { key: "sales", label: "Sales", color: "var(--chart-sales)", dash: undefined },
  { key: "marketplace_costs", label: "Marketplace Costs", color: "var(--chart-costs)", dash: "5 4" },
  { key: "contribution", label: "Contribution", color: "var(--chart-contribution)", dash: undefined },
] as const;
type SeriesKey = (typeof SERIES)[number]["key"];

type View = "daily" | "weekly" | "table";
const VIEWS: { value: View; label: string }[] = [
  { value: "daily", label: "Daily trend" },
  { value: "weekly", label: "Weekly bars" },
  { value: "table", label: "Table" },
];

/** Exact strings for display, plus rounded numbers used only for drawing. */
interface Row {
  label: string;
  axis: string;
  exact: Record<SeriesKey, DecimalString>;
  plot: Record<SeriesKey, number>;
}

function toRow(days: SeriesPoint[]): Row {
  const first = days[0].date;
  const last = days[days.length - 1].date;
  const exact = {
    sales: sumAmounts(days.map((d) => d.sales)),
    marketplace_costs: sumAmounts(days.map((d) => d.marketplace_costs)),
    contribution: sumAmounts(days.map((d) => d.contribution)),
  };
  return {
    label: formatPeriod({ from: first, to: last }),
    axis: formatDay(first),
    exact,
    plot: {
      sales: toPlotValue(exact.sales),
      marketplace_costs: toPlotValue(exact.marketplace_costs),
      contribution: toPlotValue(exact.contribution),
    },
  };
}

function toRows(series: SeriesPoint[], daysPerRow: number): Row[] {
  const rows: Row[] = [];
  for (let i = 0; i < series.length; i += daysPerRow) rows.push(toRow(series.slice(i, i + daysPerRow)));
  return rows;
}

const formatTick = (value: number) =>
  Math.abs(value) >= 1000 ? `${(value / 1000).toLocaleString("en-US")}k` : String(value);

export default function PerformanceChart({ series }: { series: SeriesPoint[] }) {
  const [view, setView] = useState<View>("daily");
  const [hidden, setHidden] = useState<SeriesKey[]>([]);

  const rows = useMemo(() => toRows(series, view === "weekly" ? 7 : 1), [series, view]);
  const shown = SERIES.filter(({ key }) => !hidden.includes(key));

  function toggle(key: SeriesKey) {
    if (hidden.includes(key)) setHidden(hidden.filter((k) => k !== key));
    else if (shown.length > 1) setHidden([...hidden, key]);
  }

  return (
    <Card aria-labelledby="chart-title">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="chart-title" className="font-semibold">Sales, Marketplace Costs and Contribution</h2>
          <p className="text-xs text-muted-foreground">
            {view === "weekly"
              ? "AED per 7 days from the start of the range. The last bar group may be shorter."
              : "AED per day"}
          </p>
        </div>
        <Segmented label="Chart view" value={view} onValueChange={setView} options={VIEWS} />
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
                <line x1="0" y1="4" x2="16" y2="4" stroke={color} strokeWidth="3" strokeDasharray={view === "daily" ? dash : undefined} />
              </svg>
              {label}
            </button>
          );
        })}
      </div>

      {view === "table" ? (
        <div className="mt-4 h-[320px] overflow-auto rounded-lg border" tabIndex={0} role="region" aria-label="Daily figures">
          <table className="w-full text-sm">
            <caption className="sr-only">Daily figures in AED</caption>
            <thead className="sticky top-0 bg-subtle text-xs">
              <tr>
                <th scope="col" className="px-3 py-2 text-left font-medium">Date</th>
                {shown.map(({ key, label }) => (
                  <th key={key} scope="col" className="px-3 py-2 text-right font-medium">{label}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y">
              {rows.map((row) => (
                <tr key={row.label} className="hover:bg-subtle">
                  <th scope="row" className="num px-3 py-2 text-left font-normal whitespace-nowrap">{row.label}</th>
                  {shown.map(({ key }) => (
                    <td key={key} className="px-3 py-2 text-right"><Money value={row.exact[key]} currency={false} /></td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <motion.div
          key={view} className="mt-4 h-[320px]"
          initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.25 }}
        >
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart
              data={rows} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} barGap={2} barCategoryGap="28%"
              title="Sales, marketplace costs and contribution over time. The Table view lists every figure."
            >
              <CartesianGrid vertical={false} stroke="var(--border)" />
              <XAxis
                dataKey="axis" tickLine={false} axisLine={false} minTickGap={28} tickMargin={8}
                tick={{ fill: "var(--muted-foreground)", fontSize: 11, className: "num" }}
              />
              <YAxis
                width={44} tickLine={false} axisLine={false} tickFormatter={formatTick}
                tick={{ fill: "var(--muted-foreground)", fontSize: 11, className: "num" }}
              />
              <ReferenceLine y={0} stroke="var(--input)" />
              <Tooltip
                isAnimationActive={false}
                cursor={view === "weekly" ? false : { stroke: "var(--muted-foreground)", strokeWidth: 1 }}
                content={({ active, payload }) => (
                  <ChartTooltip row={active ? (payload?.[0]?.payload as Row | undefined) : undefined} keys={shown} />
                )}
              />
              {shown.map(({ key, label, color, dash }) =>
                view === "weekly" ? (
                  <Bar
                    key={key} dataKey={`plot.${key}`} name={label} fill={color} radius={[4, 4, 0, 0]}
                    maxBarSize={28} isAnimationActive={false}
                  />
                ) : (
                  <Area
                    key={key} dataKey={`plot.${key}`} name={label} type="monotone" stroke={color}
                    strokeWidth={2} strokeDasharray={dash} fill={color}
                    fillOpacity={key === "contribution" ? 0.14 : 0}
                    dot={rows.length === 1 ? { r: 4, fill: color } : false}
                    activeDot={{ r: 4, stroke: "var(--card)", strokeWidth: 2 }}
                    isAnimationActive={false}
                  />
                ),
              )}
            </ComposedChart>
          </ResponsiveContainer>
        </motion.div>
      )}
    </Card>
  );
}

function ChartTooltip({ row, keys }: { row: Row | undefined; keys: readonly (typeof SERIES)[number][] }) {
  if (!row) return null;
  return (
    <div className="rounded-lg border bg-popover px-3 py-2.5 text-xs shadow-lg">
      <p className="num mb-1.5 font-medium">{row.label}</p>
      <dl className="grid grid-cols-[auto_auto] gap-x-4 gap-y-1">
        {keys.map(({ key, label, color }) => (
          <div key={key} className="contents">
            <dt className="flex items-center gap-1.5 text-muted-foreground">
              <span className="h-2 w-2 rounded-[2px]" style={{ background: color }} aria-hidden /> {label}
            </dt>
            <dd className="text-right"><Money value={row.exact[key]} /></dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
