"use client";

import { useId } from "react";
import { Bar, BarChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { cn } from "@/lib/utils";

export const ROW_HEIGHT = 36;

export interface BarRow {
  key: string;
  label: string;
  sub?: string;
  /** Lengths for the drawing only. One part has a length and the others are 0. */
  parts: Record<string, number>;
  figure: React.ReactNode;
  tip: React.ReactNode;
}

interface BarListProps {
  rows: BarRow[];
  parts: { key: string; color: string }[];
  picked: string | null;
  onPick: (key: string) => void;
  title: string;
}

/** Lying bars between a name, which is a button, and the exact figure. */
export function BarList({ rows, parts, picked, onPick, title }: BarListProps) {
  const id = useId();
  return (
    <div className="grid grid-cols-[minmax(0,8.75rem)_minmax(0,1fr)_auto] gap-x-2 sm:gap-x-3 sm:grid-cols-[minmax(0,9rem)_minmax(0,1fr)_auto]">
      <ul>
        {rows.map((row) => (
          <li key={row.key} style={{ height: ROW_HEIGHT }} className="flex items-center">
            <button
              type="button" aria-pressed={row.key === picked} onClick={() => onPick(row.key)}
              className={cn(
                "-ml-2 w-full rounded-md px-2 py-1 text-left text-xs leading-tight hover:bg-subtle",
                row.key === picked && "bg-primary-tint text-primary-ink",
              )}
            >
              <span className="block truncate font-medium">{row.label}</span>
              {row.sub && <span className="block truncate text-[0.6875rem] text-muted-foreground">{row.sub}</span>}
            </button>
          </li>
        ))}
      </ul>
      <div style={{ height: rows.length * ROW_HEIGHT }} className="min-w-0 cursor-pointer">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={rows} layout="vertical" margin={{ top: 0, right: 0, bottom: 0, left: 0 }} title={title}
            stackOffset="sign"
            onClick={({ activeTooltipIndex }) => {
              const row = rows[Number(activeTooltipIndex ?? NaN)];
              if (row) onPick(row.key);
            }}
          >
            <defs>
              {parts.map(({ key, color }) => (
                <linearGradient key={key} id={`${id}-${key}`} x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor={color} stopOpacity={0.55} />
                  <stop offset="100%" stopColor={color} />
                </linearGradient>
              ))}
            </defs>
            <XAxis type="number" hide domain={[(low: number) => Math.min(0, low), (high: number) => Math.max(0, high)]} />
            <YAxis type="category" dataKey="key" hide />
            <ReferenceLine x={0} stroke="var(--input)" />
            <Tooltip
              isAnimationActive={false} cursor={{ fill: "var(--subtle)" }}
              content={({ active, payload }) => (active ? (payload?.[0]?.payload as BarRow | undefined)?.tip : null) ?? null}
            />
            {parts.map(({ key }) => (
              <Bar
                key={key} dataKey={`parts.${key}`} stackId="all" fill={`url(#${id}-${key})`} barSize={10}
                radius={[0, 4, 4, 0]} isAnimationActive={false}
              />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
      <ul className="text-right text-xs">
        {rows.map((row) => (
          <li key={row.key} style={{ height: ROW_HEIGHT }} className="flex items-center justify-end">{row.figure}</li>
        ))}
      </ul>
    </div>
  );
}
