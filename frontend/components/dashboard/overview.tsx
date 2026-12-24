"use client";

import { FlaskConical } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback } from "react";
import { useExpenses } from "@/components/expenses/expense-provider";
import { useFilters } from "@/components/layout/filters-provider";
import { Card } from "@/components/shared/card";
import { Button } from "@/components/ui/button";
import { useAsync } from "@/hooks/use-async";
import { api } from "@/lib/api";
import { formatPeriod, isInPeriod } from "@/lib/period";
import { MARKETPLACE_LABEL, type Metric } from "@/lib/types";
import { cn } from "@/lib/utils";
import { AdvisorFlags } from "./advisor-flags";
import { KpiCard } from "./kpi-card";
import { PayoutBridge } from "./payout-bridge";

const PerformanceChart = dynamic(() => import("./performance-chart"), {
  ssr: false,
  loading: () => <Skeleton className="h-[440px]" />,
});

const Skeleton = ({ className }: { className?: string }) => (
  <div aria-hidden className={cn("animate-pulse rounded-xl border bg-card motion-reduce:animate-none", className)} />
);

export function Overview() {
  const { period: { from, to }, marketplace } = useFilters();
  const { entries, loadError, periodTotals } = useExpenses();
  const load = useCallback(
    () => api.getOverview({ from, to, marketplace }),
    [from, to, marketplace],
  );
  const { data, error, loading, retry } = useAsync(load);

  // Never leave figures from the old filters under the new ones after a failure.
  if (error)
    return (
      <Card role="alert">
        <h2 className="font-semibold">The overview could not be loaded</h2>
        <p className="mt-1 text-sm text-muted-foreground">{error}</p>
        <Button variant="outline" className="mt-4" onClick={retry}>Try again</Button>
      </Card>
    );
  if (!data && loading)
    return (
      <div aria-busy="true">
        <span className="sr-only">Loading overview</span>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-40" />)}
        </div>
        <Skeleton className="mt-4 h-[440px]" />
      </div>
    );

  // The earlier report stays up while a new one loads, so its dates can differ from the selected ones.
  const sameDates = !data || (data.period.from === from && data.period.to === to);
  const expenses: Metric | null =
    periodTotals && sameDates && !loadError
      ? {
          amount: periodTotals.actual_operating_total,
          status: "incomplete",
          status_note: entries?.some((e) => e.is_sample && !e.is_scheduled && isInPeriod(e.date, { from, to }))
            ? "Includes sample entries"
            : "Counts only what you have entered",
        }
      : null;
  const expenseCard = (
    <KpiCard
      title="Total Off-Platform Expenses" caption="All marketplaces" metric={expenses}
      emptyText={loadError ? "Could not load expenses" : "Loading"}
    />
  );

  if (!data)
    return (
      <div className="space-y-4">
        <p className="num text-xs text-muted-foreground">{formatPeriod({ from, to })}</p>
        <div className="grid gap-4 md:grid-cols-2">
          {expenseCard}
          <Card>
            <h2 className="font-semibold">Sales and payout figures are in Analytics</h2>
            <p className="mt-1 text-sm text-muted-foreground">
              They come from your saved statements. The contribution and the figures by product are still being built,
              and no estimate is shown in their place.
            </p>
            <Button asChild variant="outline" className="mt-4"><Link href="/analytics">Open Analytics</Link></Button>
          </Card>
        </div>
      </div>
    );

  return (
    <div aria-busy={loading} className={cn("space-y-4 transition-opacity", loading && "opacity-60")}>
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <p>
          <span className="num">{formatPeriod(data.period)}</span>, {MARKETPLACE_LABEL[data.marketplace]}
          {loading && ". Updating…"}
        </p>
        {data.is_sample && (
          <p className="inline-flex items-center gap-1.5 rounded-md border border-dashed px-2 py-1 font-medium text-foreground">
            <FlaskConical className="size-3.5" aria-hidden /> Sample data, not your real figures
          </p>
        )}
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard title="Net Sales (Ex-VAT)" metric={data.net_sales_ex_vat} />
        <KpiCard
          title="Contribution after Marketplace Costs" caption="Before COGS" primary
          metric={data.contribution_after_marketplace_costs}
        />
        <KpiCard title="Expected Payout" metric={data.expected_payout} />
        {expenseCard}
      </div>

      <PerformanceChart series={data.series} />

      <div className="grid gap-4 xl:grid-cols-2">
        <PayoutBridge lines={data.profit_to_payout_bridge} />
        <AdvisorFlags compact />
      </div>
    </div>
  );
}
