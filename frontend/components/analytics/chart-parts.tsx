import { ChevronRight } from "lucide-react";
import { Money } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import type { warnings } from "@/lib/analytics";

export const AXIS_TICK = { fill: "var(--muted-foreground)", fontSize: 11, className: "num" };

export function Swatch({ color, hollow }: { color: string; hollow?: boolean }) {
  return (
    <span
      aria-hidden className="size-2 shrink-0 rounded-[2px]"
      style={hollow ? { border: `1.5px solid ${color}` } : { background: color }}
    />
  );
}

export function Legend({ items }: { items: { label: string; color: string; hollow?: boolean }[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
      {items.map((item) => (
        <li key={item.label} className="flex items-center gap-1.5"><Swatch {...item} /> {item.label}</li>
      ))}
    </ul>
  );
}

interface TipProps {
  title: string;
  lines: { label: string; color?: string; amount?: string; text?: string }[];
  badges?: ReturnType<typeof warnings>;
  hint?: string;
}

/** The exact amounts, never the rounded ones that place a mark. */
export function Tip({ title, lines, badges = [], hint }: TipProps) {
  return (
    <div className="max-w-72 rounded-lg border bg-popover px-3 py-2.5 text-xs shadow-lg">
      <p className="num mb-1.5 font-medium">{title}</p>
      <dl className="grid grid-cols-[auto_auto] gap-x-4 gap-y-1">
        {lines.map(({ label, color, amount, text }) => (
          <div key={label} className="contents">
            <dt className="flex items-center gap-1.5 text-muted-foreground">{color && <Swatch color={color} />} {label}</dt>
            <dd className="num text-right">{amount === undefined ? text : <Money value={amount} />}</dd>
          </div>
        ))}
      </dl>
      {badges.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1">{badges.map((badge) => <StatusBadge key={badge.label} {...badge} />)}</div>
      )}
      {hint && <p className="mt-2 text-muted-foreground">{hint}</p>}
    </div>
  );
}

/** A long explanation, folded under the short version of itself. */
export function Note({ summary, children }: { summary: React.ReactNode; children: React.ReactNode }) {
  return (
    <details className="group">
      <summary className="flex w-fit cursor-pointer list-none flex-wrap items-center gap-1.5 rounded-sm hover:text-foreground [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-3.5 shrink-0 transition-transform group-open:rotate-90 motion-reduce:transition-none" aria-hidden />
        {summary}
      </summary>
      <p className="mt-1.5 pl-5 leading-relaxed">{children}</p>
    </details>
  );
}
