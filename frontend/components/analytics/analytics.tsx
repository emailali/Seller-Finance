"use client";

import { ArrowRight, ChevronDown, PencilLine, RefreshCw, X } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useRef, useState } from "react";
import { useFilters } from "@/components/layout/filters-provider";
import { Card } from "@/components/shared/card";
import { Money } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { Tag } from "@/components/shared/tag";
import { Button } from "@/components/ui/button";
import { useAsync } from "@/hooks/use-async";
import { formatCount, HEALTH, isZero, rowsText, statementKey } from "@/lib/analytics";
import { api } from "@/lib/api";
import { formatDate, formatPeriod, startOfMonth, type Period } from "@/lib/period";
import { MARKETPLACE_LABEL, type Analytics as Data, type DeductionKey } from "@/lib/types";
import { cn } from "@/lib/utils";
import { DataHealth } from "./data-health";
import { KpiStrip } from "./kpi-strip";
import { LifecycleStrip } from "./lifecycle-strip";
import { OrdersTable } from "./orders-table";
import { StatementsTable } from "./statements-table";
import { useOrders, type OrderFilters } from "./use-orders";

const loading = () => <Skeleton className="h-96" />;
const PayoutTrend = dynamic(() => import("./payout-trend").then((module) => module.PayoutTrend), { ssr: false, loading });
const FeeBreakdown = dynamic(() => import("./fee-breakdown").then((module) => module.FeeBreakdown), { ssr: false, loading });
const VatOverview = dynamic(() => import("./vat-overview").then((module) => module.VatOverview), { ssr: false, loading });

const Skeleton = ({ className }: { className?: string }) => (
  <div aria-hidden className={cn("animate-pulse rounded-xl border bg-card motion-reduce:animate-none", className)} />
);

const savedAt = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Dubai", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
});

const isFor = (data: Data | null, { from, to }: Period, marketplace: string) =>
  data?.period.from === from && data.period.to === to && data.marketplace === marketplace;

export function Analytics() {
  const { period: { from, to }, marketplace, setPreset, setCustomPeriod } = useFilters();
  const filters = `${from} ${to} ${marketplace}`;
  const [point, setPoint] = useState<(Period & { filters: string }) | null>(null);
  const [statement, setStatement] = useState<string | null>(null);
  const [deduction, setDeduction] = useState<DeductionKey | null>(null);
  // A picked point belongs to the filters it was picked under.
  const picked = point?.filters === filters ? point : null;
  const { from: first, to: last } = picked ?? { from, to };

  const whole = useAsync(useCallback(() => api.getAnalytics({ from, to, marketplace }), [from, to, marketplace]));
  const isNarrow = picked !== null;
  const part = useAsync(useCallback(
    () => (isNarrow ? api.getAnalytics({ from: first, to: last, marketplace }) : Promise.resolve(null)),
    [isNarrow, first, last, marketplace],
  ));

  const orders = useOrders({ from: first, to: last, marketplace });
  const ordersTable = useRef<HTMLElement>(null);

  const error = whole.error ?? (isNarrow ? part.error : null);
  if (error)
    return (
      <Card role="alert" className="max-w-2xl">
        <h2 className="font-semibold">The figures could not be loaded</h2>
        <p className="mt-1 text-sm text-muted-foreground">{error}</p>
        <Button variant="outline" className="mt-4" onClick={whole.error ? whole.retry : part.retry}>Try again</Button>
      </Card>
    );
  if (!whole.data && whole.loading)
    return (
      <div aria-busy="true" className="space-y-4">
        <span className="sr-only">Loading analytics</span>
        <Skeleton className="h-56" />
        <Skeleton className="h-96" />
      </div>
    );
  if (!whole.data)
    return (
      <Card className="max-w-2xl">
        <h2 className="font-semibold">Analytics needs saved statements</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          This version runs on sample data in your browser, which has no statements. No figures are made up in their place.
        </p>
      </Card>
    );

  const data = (isNarrow && part.data) || whole.data;
  // The earlier figures stay up, dimmed and with their own dates, until the new ones arrive.
  const isOld = !isFor(data, { from: first, to: last }, marketplace);
  const { health, figures } = data;
  const chosen = data.statements.some((row) => statementKey(row) === statement) ? statement : null;

  function pickPoint(next: Period) {
    setStatement(null);
    setPoint(picked?.from === next.from ? null : { from: next.from, to: next.to, filters });
  }

  /** The table is further down, so it comes into view. */
  function filterOrders(next: OrderFilters) {
    orders.setFilters(next);
    if (!Object.values(next).some(Boolean)) return;
    const isCalm = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    ordersTable.current?.scrollIntoView?.({ behavior: isCalm ? "auto" : "smooth", block: "start" });
    ordersTable.current?.focus({ preventScroll: true });
  }

  function showLatest(day: string) {
    setPreset("custom");
    setCustomPeriod({ from: startOfMonth(day), to: day });
  }

  const pill = HEALTH[health.state];
  // Orders can wait for a payout in a range without a statement.
  const strip = orders.data?.strip;
  const hasOrders = strip?.stages.some((row) => row.items > 0) || strip?.lists.some((row) => row.rows > 0);
  const lifecycle = strip && hasOrders && <LifecycleStrip strip={strip} filters={orders.filters} onFilter={filterOrders} />;
  // Null means that this server has no list of orders. A failure is said, and the figures above stay.
  const table = (hasOrders || orders.error) && <OrdersTable ref={ordersTable} orders={orders} />;
  return (
    <div aria-busy={isOld} className={cn("space-y-4 transition-opacity", isOld && "opacity-60")}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-muted-foreground">
        <StatusBadge {...pill} />
        <p role="status">
          <span className="num">{formatPeriod(data.period)}</span>, {MARKETPLACE_LABEL[data.marketplace]}
          {!isNarrow && health.state !== "empty" && <>, compared with <span className="num">{formatPeriod(data.previous_period)}</span></>}
          {isOld && ". Updating…"}
        </p>
        {isNarrow && (
          <Button variant="outline" size="sm" className="h-7" onClick={() => setPoint(null)}>
            <X aria-hidden /> Back to the whole range
          </Button>
        )}
        <p className="sm:ml-auto">
          {health.last_saved_at
            ? <>Last report saved <span className="num">{savedAt.format(new Date(health.last_saved_at))}</span> UAE time</>
            : "No report saved yet"}
        </p>
        <Link href="/uploads" className="inline-flex items-center gap-1 font-medium text-primary-ink underline-offset-4 hover:underline">
          {health.uploads_waiting > 0
            ? `${formatCount(health.uploads_waiting)} ${health.uploads_waiting === 1 ? "upload" : "uploads"} not saved yet`
            : "Go to Uploads"}
          <ArrowRight className="size-3.5" aria-hidden />
        </Link>
      </div>

      {health.state === "empty" ? (
        <>
          <Empty data={data} onShow={showLatest} />
          {lifecycle}
          {table}
        </>
      ) : (
        <>
          <Warning health={health} held={figures.held} byHand={figures.by_hand} />
          <KpiStrip data={data} points={whole.data.points} compare={!isNarrow} />
          {lifecycle}
          <div className="grid gap-4 xl:grid-cols-3">
            <div className="min-w-0 xl:col-span-2 [&>section]:h-full">
              <PayoutTrend
                points={whole.data.points} areMonths={whole.data.points_are_months}
                picked={picked?.from ?? null} onPick={pickPoint}
              />
            </div>
            <FeeBreakdown
              data={data} picked={deduction} onPick={(key) => setDeduction(key === deduction ? null : key)}
            />
          </div>
          <div className="grid gap-4 xl:grid-cols-5">
            <div className="min-w-0 xl:col-span-3 [&>section]:h-full">
              <VatOverview vat={figures.vat} points={whole.data.points} onPick={pickPoint} />
            </div>
            <div className="min-w-0 xl:col-span-2 [&>section]:h-full">
              <DataHealth data={data} picked={chosen} onPick={(key) => setStatement(key === chosen ? null : key)} />
            </div>
          </div>
          <StatementsTable
            data={data} deduction={deduction} picked={chosen}
            onClear={() => (chosen ? setStatement(null) : setDeduction(null))}
            onOrders={hasOrders ? (id, name) => filterOrders({ statement: { id, name } }) : undefined}
          />
          {table}
        </>
      )}
    </div>
  );
}

/** Says what the net payout does not include or could not be checked against. The reasons are one click away. */
function Warning({ health, held, byHand }: {
  health: Data["health"]; held: Data["figures"]["held"]; byHand: Data["figures"]["by_hand"];
}) {
  const { failed, not_possible: unchecked } = health.balances;
  const statements = (count: number) => `${formatCount(count)} ${count === 1 ? "statement" : "statements"}`;
  if (!held.rows && !failed && !unchecked && !byHand.rows && !byHand.rebuilt_statements) return null;
  return (
    <Card aria-label="Before you rely on these figures" className="border-status-estimated/40 px-4 py-2.5 text-xs">
      <details className="group">
        <summary className="flex cursor-pointer list-none flex-wrap items-center gap-2 rounded-sm [&::-webkit-details-marker]:hidden">
          {failed > 0 && <StatusBadge status="discrepancy" label={`${formatCount(failed)} ${failed === 1 ? "does" : "do"} not match`} />}
          {held.rows > 0 && <StatusBadge status="estimated" label={`${rowsText(held.rows)} held`} />}
          {unchecked > 0 && <StatusBadge status="incomplete" label={`${formatCount(unchecked)} cannot be checked`} />}
          {byHand.rows > 0 && <Tag icon={PencilLine}>{rowsText(byHand.rows)} decided by hand</Tag>}
          {byHand.rebuilt_statements > 0 && <Tag icon={RefreshCw}>{formatCount(byHand.rebuilt_statements)} rebuilt</Tag>}
          {held.rows > 0 && (
            <span className="text-muted-foreground">
              {isZero(held.amount)
                ? "Held rows are in none of the figures."
                : <><Money value={held.amount} className="text-foreground" /> held, not in the net payout</>}
            </span>
          )}
          <span className="ml-auto flex items-center gap-1 text-muted-foreground group-hover:text-foreground">
            What this means
            <ChevronDown className="size-3.5 transition-transform group-open:rotate-180 motion-reduce:transition-none" aria-hidden />
          </span>
        </summary>
        <ul className="mt-2.5 space-y-1.5 border-t pt-2.5 text-muted-foreground">
          {failed > 0 && (
            <li>{statements(failed)} did not add up to the total in the report, in Noon&apos;s list of payouts or at the bank.</li>
          )}
          {held.rows > 0 && (
            <li>
              Held rows could not be read with certainty. They wait for review and change no figure on this page.
              {held.rows_without_amount > 0 && ` The amount of ${rowsText(held.rows_without_amount)} could not be read.`}
            </li>
          )}
          {unchecked > 0 && (
            <li>{statements(unchecked)} {unchecked === 1 ? "has" : "have"} no total to compare with, so nothing confirms the payout.</li>
          )}
          {byHand.rows > 0 && (
            <li>
              A member said what {rowsText(byHand.rows)} {byHand.rows === 1 ? "is" : "are"}. Together they change the net payout
              by <Money value={byHand.amount} />.
              {byHand.typed_rows > 0 && (
                <> Of that, <Money value={byHand.typed_amount} /> was typed in because the report&apos;s amount could not be read. No check counts it.</>
              )}
            </li>
          )}
          {byHand.rebuilt_statements > 0 && (
            <li>
              {statements(byHand.rebuilt_statements)} {byHand.rebuilt_statements === 1 ? "was" : "were"} read again from the same
              file, and took the place of the earlier import.
            </li>
          )}
        </ul>
      </details>
    </Card>
  );
}

function Empty({ data, onShow }: { data: Data; onShow: (day: string) => void }) {
  const latest = data.latest_statement_on;
  return (
    <Card className="grid place-items-center px-6 py-16 text-center">
      <h2 className="font-semibold">{latest ? "No statement ended in this range" : "No statements yet"}</h2>
      <p className="mt-1 max-w-md text-sm text-muted-foreground">
        {latest
          ? <>A statement counts on the day it ends. Your latest one ended on <span className="num">{formatDate(latest)}</span>.</>
          : "Upload an Amazon.ae or Noon report and confirm it. Its sales, fees and payout then appear here."}
      </p>
      {latest
        ? <Button className="mt-4 hover:bg-primary-hover" onClick={() => onShow(latest)}>Show that month</Button>
        : <Button asChild className="mt-4 hover:bg-primary-hover"><Link href="/uploads">Upload a report</Link></Button>}
    </Card>
  );
}
