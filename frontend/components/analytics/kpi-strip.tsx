import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import { Money } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import {
  changeOf, formatCount, formatPercent, plotPercent, pointsOf, rowsText, type Change,
} from "@/lib/analytics";
import { toPlotFils } from "@/lib/money";
import { formatPeriod } from "@/lib/period";
import type { Analytics, AnalyticsPoint, DataStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

interface KpiStripProps {
  data: Analytics;
  /** The whole range, also while one point of it is picked. */
  points: AnalyticsPoint[];
  /** A single picked day has no useful earlier range. */
  compare: boolean;
}

export function KpiStrip({ data, points, compare }: KpiStripProps) {
  const { gross_sales: gross, net_payout: net, fee_drag: drag, vat, held } = data.figures;
  const before = formatPeriod(data.previous_period);
  const ended = points.filter((point) => point.statements > 0);
  const trend = (value: (point: AnalyticsPoint) => number | null, of = ended) => of.map(value);
  return (
    <div className="grid gap-px overflow-hidden rounded-xl border bg-border sm:grid-cols-2 xl:grid-cols-5">
      <Tile
        title="Gross Sales" caption="Products as printed, before rebates, refunds and fees" status={gross.status}
        change={compare ? changeOf(gross.change_percent) : null} before={before} compare={compare} better="up"
        trend={trend((point) => toPlotFils(point.gross_sales))} color="var(--chart-sales)"
      >
        <Money value={gross.amount} />
      </Tile>
      <Tile
        title="Net Payout" caption="Without held rows. Not a profit." status={net.status} primary
        change={compare ? changeOf(net.change_percent) : null} before={before} compare={compare} better="up"
        trend={trend((point) => toPlotFils(point.net_payout))} color="var(--chart-contribution)"
      >
        <Money value={net.amount} />
      </Tile>
      <Tile
        title="Effective Fee Drag" caption="Marketplace fees as a share of gross sales" status={drag.status}
        change={compare ? pointsOf(drag.percent, drag.previous) : null} before={before} compare={compare} better="down"
        trend={trend((point) => plotPercent(point.fee_drag_percent))} color="var(--chart-costs)"
      >
        <Share value={drag.percent} />
      </Tile>
      <Tile
        title="VAT" caption="What the reports show, not what was paid to the tax authority" status={vat.status}
        note={vat.lines_without_vat_facts > 0
          ? `Unknown for ${formatCount(vat.lines_without_vat_facts)} ${vat.lines_without_vat_facts === 1 ? "line" : "lines"}`
          : undefined}
        trend={trend((point) => toPlotFils(point.vat_on_sales))} color="var(--chart-sales)"
      >
        <dl className="grid grid-cols-[1fr_auto] items-baseline gap-x-2 text-base">
          <dt className="text-xs font-normal text-muted-foreground">On sales</dt>
          <dd className="text-right"><Money value={vat.on_sales} /></dd>
          <dt className="text-xs font-normal text-muted-foreground">In fees</dt>
          <dd className="text-right"><Money value={vat.on_fees} /></dd>
        </dl>
      </Tile>
      <Tile
        title="Held-Row Rate" caption="Rows waiting for review" status={held.rows > 0 ? "estimated" : held.status}
        label={held.rows > 0 ? "Needs review" : held.rows_read > 0 ? "Nothing held" : undefined}
        note={held.rows_read > 0 ? `${formatCount(held.rows)} of ${rowsText(held.rows_read)}` : undefined}
        change={compare ? pointsOf(held.percent, held.previous) : null} before={before} compare={compare} better="down"
        trend={trend((point) => plotPercent(point.held_percent), points)} color="var(--status-estimated)"
      >
        <Share value={held.percent} />
      </Tile>
    </div>
  );
}

const Share = ({ value }: { value: string | null }) =>
  value === null
    ? <span className="text-sm font-normal text-muted-foreground">Nothing to compare</span>
    : <span className="num">{formatPercent(value)}</span>;

interface TileProps {
  title: string;
  caption: string;
  status: DataStatus;
  label?: string;
  note?: string;
  change?: Change | null;
  before?: string;
  better?: "up" | "down";
  /** Say so when there is no change to show. */
  compare?: boolean;
  trend: (number | null)[];
  color: string;
  primary?: boolean;
  children: React.ReactNode;
}

function Tile({ title, caption, status, label, note, change, compare, before, better, trend, color, primary, children }: TileProps) {
  return (
    <section
      aria-label={title}
      className={cn("flex min-w-0 flex-col bg-card p-4 last:sm:max-xl:col-span-2", primary && "bg-linear-to-b from-primary-tint to-transparent")}
    >
      <h2 className="text-sm font-medium">{title}</h2>
      <p className="mt-0.5 text-xs text-muted-foreground xl:min-h-8">{caption}</p>
      <div className="mt-3 flex min-h-12 flex-col justify-center text-2xl font-semibold tracking-tight">{children}</div>
      <div className="mt-2 flex h-5 items-center text-xs">
        {change && <Delta {...change} better={better} before={before} />}
        {!change && (note || compare) && <span className="num text-muted-foreground">{note ?? "Nothing earlier to compare with"}</span>}
      </div>
      <Sparkline values={trend} color={color} />
      <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
        <StatusBadge status={status} label={label} />
        {change && note && <span className="num text-muted-foreground">{note}</span>}
      </div>
    </section>
  );
}

function Delta({ direction, text, better, before }: Change & { better?: "up" | "down"; before?: string }) {
  const Icon = direction === "up" ? ArrowUpRight : direction === "down" ? ArrowDownRight : Minus;
  return (
    <span title={`Compared with ${before}`} className="flex min-w-0 items-center gap-1 text-muted-foreground">
      <span
        className={cn(
          "num flex shrink-0 items-center gap-0.5 font-medium whitespace-nowrap",
          direction !== "same" && (direction === better ? "text-primary-ink" : "text-status-discrepancy-ink"),
        )}
      >
        <Icon className="size-3.5" aria-hidden />
        {direction === "same" ? "No change" : <><span className="sr-only">{direction === "up" ? "Up" : "Down"} </span>{text}</>}
      </span>
      <span className="truncate">vs {before}</span>
    </span>
  );
}

/** Shape only. The figures behind it are in the table view of the payout trend. */
function Sparkline({ values, color }: { values: (number | null)[]; color: string }) {
  const known = values.flatMap((value, index) => (value === null ? [] : [{ index, value }]));
  if (known.length < 2) return <div aria-hidden className="mt-2 h-7 border-b border-dashed" />;
  const low = Math.min(0, ...known.map(({ value }) => value));
  const high = Math.max(0, ...known.map(({ value }) => value));
  const place = ({ index, value }: { index: number; value: number }) =>
    `${((index / (values.length - 1)) * 100).toFixed(2)},${(26 - ((value - low) / (high - low || 1)) * 24).toFixed(2)}`;
  const line = known.map(place).join(" ");
  const [first] = place(known[0]).split(",");
  const [last] = place(known[known.length - 1]).split(",");
  return (
    <svg aria-hidden viewBox="0 0 100 28" preserveAspectRatio="none" className="mt-2 h-7 w-full overflow-visible">
      <polygon points={`${first},28 ${line} ${last},28`} fill={color} opacity="0.12" />
      <polyline points={line} fill="none" stroke={color} strokeWidth="1.5" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}
