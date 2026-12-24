import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import { useId } from "react";
import { InfoTip } from "@/components/shared/info-tip";
import { Money } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import {
  changeOf, formatCount, formatPercent, plotPercent, pointsOf, rowsText, type Change,
} from "@/lib/analytics";
import { formatAmount, toPlotFils } from "@/lib/money";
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
  const before = compare ? formatPeriod(data.previous_period) : undefined;
  const ended = points.filter((point) => point.statements > 0);
  const trend = (value: (point: AnalyticsPoint) => number | null) => ended.map(value);
  return (
    <div className="grid gap-px overflow-hidden rounded-xl border bg-border grid-cols-2 xl:grid-cols-5">
      <Tile
        title="Gross Sales" caption="Before rebates and fees" status={gross.status}
        info="Products as printed in the reports, before rebates, refunds and fees."
        change={changeOf(gross.change_percent)} before={before} better="up"
        visual={<Sparkline values={trend((point) => toPlotFils(point.gross_sales))} color="var(--chart-sales)" />}
      >
        <HeroMoney value={gross.amount} />
      </Tile>
      <Tile
        title="Net Payout" caption="Without held rows, not profit" status={net.status} primary
        info="What the statements add up to after every step below. Held rows are not in it, and it is not a profit: product costs and your own expenses are not taken off."
        change={changeOf(net.change_percent)} before={before} better="up"
        visual={<Sparkline values={trend((point) => toPlotFils(point.net_payout))} color="var(--chart-contribution)" />}
      >
        <HeroMoney value={net.amount} />
      </Tile>
      <Tile
        title="Effective Fee Drag" caption="Fees as a share of sales" status={drag.status}
        info="Commission, fulfilment, storage, advertising and other marketplace fees, as a share of gross sales. VAT, refunds and reserves are not in it."
        change={pointsOf(drag.percent, drag.previous)} before={before} better="down"
        visual={<Sparkline values={trend((point) => plotPercent(point.fee_drag_percent))} color="var(--chart-costs)" />}
      >
        <HeroShare value={drag.percent} />
      </Tile>
      <Tile
        title="VAT" caption="On sales, as reported" status={vat.status}
        info="What the reports show, not what was paid to the tax authority. Lines whose VAT the reports do not settle are in neither figure. Their possible range is under VAT in the Reports."
        extra={<>In fees <Money value={vat.on_fees} className="text-foreground" /></>}
        note={vat.lines_without_vat_facts > 0
          ? `${formatCount(vat.lines_without_vat_facts)} ${vat.lines_without_vat_facts === 1 ? "line" : "lines"} unknown`
          : undefined}
        visual={<Sparkline values={trend((point) => toPlotFils(point.vat_on_sales))} color="var(--chart-sales)" />}
      >
        <HeroMoney value={vat.on_sales} />
      </Tile>
      <Tile
        title="Held-Row Rate" caption="Rows waiting for review" status={held.rows > 0 ? "estimated" : held.status}
        info="Rows that could not be read with certainty. They are held for review and are in none of the figures."
        label={held.rows > 0 ? "Needs review" : held.rows_read > 0 ? "Nothing held" : undefined}
        note={held.rows_read > 0 ? `${formatCount(held.rows)} of ${rowsText(held.rows_read)}` : undefined}
        change={pointsOf(held.percent, held.previous)} before={before} better="down"
        visual={<Ticks held={held.rows} read={held.rows_read} />}
      >
        <HeroShare value={held.percent} />
      </Tile>
    </div>
  );
}

/** As large as the card allows, so that a long amount shrinks and is never cut. A mono figure is 0.6em wide. */
const heroSize = (figures: number, em = 0) => ({ fontSize: `min(1.75rem, ${(100 / (figures * 0.6 + em)).toFixed(2)}cqi)` });

const HeroMoney = ({ value }: { value: string }) => (
  <span style={heroSize(formatAmount(value).length, 1.8)}><Money value={value} /></span>
);

const HeroShare = ({ value }: { value: string | null }) =>
  value === null
    ? <span className="text-sm font-normal text-muted-foreground">Nothing to compare</span>
    : <span className="num" style={heroSize(value.length + 1)}>{formatPercent(value)}</span>;

interface TileProps {
  title: string;
  /** A few words. The full explanation is in `info`. */
  caption: string;
  info: string;
  status: DataStatus;
  label?: string;
  note?: string;
  extra?: React.ReactNode;
  change?: Change | null;
  /** The earlier range, or nothing while no comparison makes sense. */
  before?: string;
  better?: "up" | "down";
  visual: React.ReactNode;
  primary?: boolean;
  children: React.ReactNode;
}

function Tile({
  title, caption, info, status, label, note, extra, change, before, better, visual, primary, children,
}: TileProps) {
  return (
    <section
      aria-label={title}
      className={cn("flex min-w-0 flex-col bg-card p-3 sm:p-4 last:max-xl:col-span-2", primary && "bg-linear-to-b from-primary-tint to-transparent")}
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-medium">{title}</h2>
        <InfoTip about={title}>
          <p>{info}</p>
          {better && before && (
            <p className="text-muted-foreground">
              {change ? "Compared with" : "Nothing to compare with in"} <span className="num">{before}</span>.
            </p>
          )}
        </InfoTip>
      </div>
      <p className="text-xs text-muted-foreground sm:truncate">{caption}</p>
      <div className="@container mt-2 flex h-10 items-center leading-none font-semibold tracking-tight">{children}</div>
      <div className="mt-1 flex min-h-6 flex-wrap items-center gap-1.5 text-xs">
        {before && change && <Delta {...change} better={better} before={before} />}
        <StatusBadge status={status} label={label} />
      </div>
      <div className="mt-auto pt-3">{visual}</div>
      <p className="mt-2 flex min-h-4 flex-wrap justify-between gap-x-2 text-[0.6875rem] text-muted-foreground">
        {extra && <span>{extra}</span>}
        {note && <span className="tabular-nums">{note}</span>}
      </p>
    </section>
  );
}

function Delta({ direction, text, better, before }: Change & { better?: "up" | "down"; before: string }) {
  const Icon = direction === "up" ? ArrowUpRight : direction === "down" ? ArrowDownRight : Minus;
  return (
    <span
      title={`Compared with ${before}`}
      className={cn(
        "num inline-flex shrink-0 items-center gap-0.5 rounded-md bg-subtle px-1.5 py-0.5 font-medium whitespace-nowrap",
        direction === "same" ? "text-muted-foreground" : direction === better ? "text-primary-ink" : "text-status-discrepancy-ink",
      )}
    >
      <Icon className="size-3.5" aria-hidden />
      {direction === "same" ? "No change" : <><span className="sr-only">{direction === "up" ? "Up" : "Down"} </span>{text}</>}
    </span>
  );
}

/** Shape only. The figures behind it are in the table view of the payout trend. */
function Sparkline({ values, color }: { values: (number | null)[]; color: string }) {
  const id = useId();
  const known = values.flatMap((value, index) => (value === null ? [] : [{ index, value }]));
  // One date has no shape. A dot on a rule says so, where a flat line would claim that nothing changed.
  if (known.length < 2)
    return (
      <div aria-hidden className="relative h-8">
        <span className="absolute inset-x-0 top-1/2 border-t border-dashed" />
        {known.length === 1 && (
          <span className="absolute top-1/2 left-1/2 size-2 -translate-1/2 rounded-full ring-2 ring-card" style={{ background: color }} />
        )}
      </div>
    );
  const low = Math.min(0, ...known.map(({ value }) => value));
  const high = Math.max(0, ...known.map(({ value }) => value));
  const spots = known.map(({ index, value }) => ({
    x: (index / (values.length - 1)) * 100, y: 29 - ((value - low) / (high - low || 1)) * 26,
  }));
  const line = spots.map(({ x, y }) => `${x.toFixed(2)},${y.toFixed(2)}`).join(" ");
  const last = spots[spots.length - 1];
  return (
    <div aria-hidden className="relative mr-1 h-8">
      <svg viewBox="0 0 100 32" preserveAspectRatio="none" className="size-full overflow-visible">
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity="0.32" />
            <stop offset="100%" stopColor={color} stopOpacity="0" />
          </linearGradient>
        </defs>
        <polygon points={`${spots[0].x},32 ${line} ${last.x},32`} fill={`url(#${id})`} />
        <polyline points={line} fill="none" stroke={color} strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
      </svg>
      <span
        className="absolute size-1.5 -translate-1/2 rounded-full ring-2 ring-card"
        style={{ left: `${last.x}%`, top: `${(last.y / 32) * 100}%`, background: color }}
      />
    </div>
  );
}

const TICKS = 24;

/** Any held row lights at least one tick, and any converted row leaves at least one unlit. */
function Ticks({ held, read }: { held: number; read: number }) {
  const lit = held === 0 ? 0 : held === read ? TICKS : Math.min(TICKS - 1, Math.max(1, Math.round((held / read) * TICKS)));
  return (
    <div aria-hidden className="flex h-8 max-w-64 items-center gap-[3px]">
      {Array.from({ length: TICKS }, (_, index) => (
        <span key={index} className={cn("h-4 min-w-0 flex-1 rounded-full", index < lit ? "bg-status-estimated" : "bg-input/70")} />
      ))}
    </div>
  );
}
