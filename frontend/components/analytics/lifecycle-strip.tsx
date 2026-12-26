import { useId } from "react";
import { Card } from "@/components/shared/card";
import { Money } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { formatCount, isZero } from "@/lib/analytics";
import { itemsText, MATCH, stageBadge, STAGE_LABEL } from "@/lib/orders";
import type { OrderMatch, OrderStage, OrderStrip } from "@/lib/types";
import { SIDE_LABEL, SIDE_STATE_LABEL } from "@/lib/uploads";
import { cn } from "@/lib/utils";
import { Note } from "./chart-parts";
import type { OrderFilters } from "./use-orders";

type StageTotal = OrderStrip["stages"][number];

/** The figure that says most about a stage, and what kind of figure it is. They are not of one kind. */
function headline(row: StageTotal): { amount: string; text: string } {
  switch (row.stage) {
    case "refunded":
      return { amount: row.net_in_range, text: "on statements, after refunds" };
    case "refund_pending":
      return isZero(row.refund_requested)
        ? { amount: row.net_in_range, text: "on statements so far" }
        : { amount: row.refund_requested, text: "asked for, not deducted yet" };
    case "awaiting_payout":
    case "unverified":
      return isZero(row.order_price) && !isZero(row.net_in_range)
        ? { amount: row.net_in_range, text: "on statements" }
        : { amount: row.order_price, text: "order value before fees" };
    default:
      return { amount: row.net_in_range, text: "on statements, after fees" };
  }
}

interface LifecycleStripProps {
  strip: OrderStrip;
  filters: OrderFilters;
  onFilter: (filters: OrderFilters) => void;
}

export function LifecycleStrip({ strip, filters, onFilter }: LifecycleStripProps) {
  const id = useId();
  const pickStage = (stage: OrderStage) => onFilter({ ...filters, stage: filters.stage === stage ? undefined : stage });
  const pickMatch = (match: OrderMatch) => onFilter({ ...filters, match: filters.match === match ? undefined : match });
  const missing = strip.matches.reduce((sum, row) => sum + row.needs_orders_export, 0);
  return (
    <Card aria-labelledby={`${id}-title`} className="@container min-w-0 overflow-hidden p-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-5 pt-4 pb-3">
        <h2 id={`${id}-title`} className="font-semibold">Where the Money of Your Orders Stands</h2>
        <p className="text-xs text-muted-foreground">From saved reports only. Pick a step to see its orders.</p>
      </div>
      <ul className="grid grid-cols-2 gap-px border-y bg-border @3xl:grid-cols-5">
        {strip.stages.filter((row) => row.stage !== "unknown" || row.items > 0).map((row) => {
          const { amount, text } = headline(row);
          return (
            <li key={row.stage} className="bg-card last:odd:col-span-2 @3xl:last:odd:col-span-1">
              <button
                type="button" aria-pressed={filters.stage === row.stage} disabled={row.items === 0 && filters.stage !== row.stage}
                onClick={() => pickStage(row.stage)}
                className={cn(
                  "flex size-full flex-col items-start gap-1 px-5 py-3 text-left transition-colors enabled:hover:bg-subtle focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring @max-xl:px-4",
                  filters.stage === row.stage && "bg-primary-tint inset-ring inset-ring-primary/50",
                )}
              >
                <StatusBadge {...stageBadge({ stage: row.stage, stage_reason: null })} />
                <Money value={amount} className={cn("mt-1 text-base font-semibold", row.items === 0 && "text-muted-foreground")} />
                <span className="text-xs text-muted-foreground">
                  <span className="num">{itemsText(row.items)}</span>, {text}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3 text-xs text-muted-foreground @max-xl:px-4">
        <span>Orders found in both reports:</span>
        <ul className="flex flex-wrap gap-1.5">
          {strip.matches.filter((row) => row.match !== "unknown" || row.items > 0).map((row) => (
            <li key={row.match}>
              <button
                type="button" aria-pressed={filters.match === row.match} onClick={() => pickMatch(row.match)}
                disabled={row.items === 0 && filters.match !== row.match}
                className={cn(
                  "inline-flex min-h-6 items-center rounded-md outline-offset-2 enabled:hover:brightness-110 disabled:opacity-60",
                  filters.match === row.match && "outline-2 outline-primary",
                )}
              >
                <StatusBadge status={MATCH[row.match].status} label={`${MATCH[row.match].label}: ${formatCount(row.items)}`} />
              </button>
            </li>
          ))}
        </ul>
        {missing > 0 && <span><span className="num">{itemsText(missing)}</span> {missing === 1 ? "needs" : "need"} an orders export</span>}
      </div>
      <div className="space-y-2 border-t px-5 py-3 text-xs text-muted-foreground @max-xl:px-4">
        <details className="group">
          <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-4 gap-y-1 rounded-sm hover:text-foreground [&::-webkit-details-marker]:hidden">
            <span>Reserve held <Money value={strip.reserve_held} className="text-foreground" /></span>
            <span>Names no order <Money value={strip.without_order} className="text-foreground" /></span>
            <span>Net payout <Money value={strip.net_payout} className="font-medium text-foreground" /></span>
            <span className="underline underline-offset-4">How this adds up</span>
          </summary>
          <dl className="mt-3 grid max-w-md grid-cols-[1fr_auto] gap-y-1 [&>dd]:text-right [&>dd]:text-foreground">
            {strip.stages.map((row) => (
              <div key={row.stage} className="contents">
                <dt>{STAGE_LABEL[row.stage]}, on statements of this range</dt>
                <dd className="text-right text-foreground"><Money value={row.net_in_range} currency={false} /></dd>
              </div>
            ))}
            <dt>Lines that name no order, such as storage, advertising and reserves</dt>
            <dd><Money value={strip.without_order} currency={false} /></dd>
            <dt className="border-t pt-1 font-medium text-foreground">Net payout, as above</dt>
            <dd className="border-t pt-1 font-medium"><Money value={strip.net_payout} currency={false} /></dd>
          </dl>
          <p className="mt-2 max-w-prose leading-relaxed">
            Order values and refunds that were only asked for are in none of these sums, and neither are held rows.
            &quot;Settled&quot; means that a saved statement has the order. It does not say that your bank received the money.
          </p>
        </details>
        {strip.lists.length > 0 && (
          <Note summary="From your lists of refunds, returns and reserves">
            {strip.lists.map((row) => (
              <span key={`${row.kind} ${row.state}`} className="block">
                {SIDE_LABEL[row.kind]}, {SIDE_STATE_LABEL[row.state].toLowerCase()}: <span className="num">{formatCount(row.rows)}</span>
                {row.rows_without_amount < row.rows && <>, <Money value={row.amount} className="text-foreground" /></>}
              </span>
            ))}
            <span className="mt-1 block">These lists repeat what statements say, so they are in no other figure.</span>
          </Note>
        )}
      </div>
    </Card>
  );
}
