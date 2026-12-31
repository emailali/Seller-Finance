"use client";

import { ArrowRight, FlaskConical } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback } from "react";
import { useExpenses } from "@/components/expenses/expense-provider";
import { useFilters } from "@/components/layout/filters-provider";
import { Card } from "@/components/shared/card";
import { InCurrency } from "@/components/shared/money";
import { NoStatements } from "@/components/shared/no-statements";
import { Button } from "@/components/ui/button";
import { useAsync } from "@/hooks/use-async";
import { formatCount } from "@/lib/analytics";
import { api } from "@/lib/api";
import { reasonText } from "@/lib/overview";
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
  const { period: { from, to }, marketplace, asked: currency } = useFilters();
  const { entries, loadError, periodTotals, currency: expensesIn } = useExpenses();
  const load = useCallback(
    () => api.getOverview({ from, to, marketplace, currency }),
    [from, to, marketplace, currency],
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
  const sameDates = !data || (data.period.from === from && data.period.to === to && data.currency === expensesIn);
  const actual = periodTotals && sameDates && !loadError ? periodTotals.actual_operating_total : null;
  const expenseCard = (
    <KpiCard
      title="Total Off-Platform Expenses" caption="All marketplaces"
      info="What you entered in the Expense Calculator for these dates. Stock purchases and scheduled entries are not in it, and it is taken off no other figure on this page."
      value={actual === null ? null : { lowest: actual, highest: actual }} status="incomplete"
      notes={[entries?.some((e) => e.is_sample && !e.is_scheduled && isInPeriod(e.date, { from, to }))
        ? "Includes sample entries"
        : "Counts only what you have entered"]}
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
              The server does not have the figures of this page yet, and no estimate is shown in their place.
            </p>
            <Button asChild variant="outline" className="mt-4"><Link href="/analytics">Open Analytics</Link></Button>
          </Card>
        </div>
      </div>
    );

  const card = (metric: Metric) => ({
    value: metric, status: metric.status, notes: metric.reasons.map((reason) => reasonText(reason, data)),
  });
  return (
    <InCurrency code={data.currency}>
      <div aria-busy={loading} className={cn("space-y-4 transition-opacity", loading && "opacity-60")}>
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
          <p role="status">
            <span className="num">{formatPeriod(data.period)}</span>, {MARKETPLACE_LABEL[data.marketplace]}, in {data.currency}
            {data.statements > 0 && !data.is_sample && (
              <>, from <span className="num">{formatCount(data.statements)}</span> saved {data.statements === 1 ? "statement" : "statements"}</>
            )}
            {loading && ". Updating…"}
          </p>
          {data.is_sample ? (
            <p className="inline-flex items-center gap-1.5 rounded-md border border-dashed px-2 py-1 font-medium text-foreground">
              <FlaskConical className="size-3.5" aria-hidden /> Sample data, not your real figures
            </p>
          ) : (
            <Link href="/analytics" className="inline-flex min-h-6 items-center gap-1 font-medium text-primary-ink underline-offset-4 hover:underline">
              Every step in Analytics <ArrowRight className="size-3.5" aria-hidden />
            </Link>
          )}
        </div>

        {data.statements === 0 ? (
          <div className="grid gap-4 xl:grid-cols-4">
            <div className="xl:col-span-3 [&>section]:h-full"><NoStatements latest={data.latest_statement_on} /></div>
            {expenseCard}
          </div>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
              <KpiCard
                title="Net Sales (Ex-VAT)" caption="After refunds and rebates"
                info="Sales less refunds and your discounts, without VAT, on statements that ended in this range."
                {...card(data.net_sales_ex_vat)}
              />
              <KpiCard
                title="Contribution after Marketplace Costs" caption="Before COGS and your expenses" primary
                info="Net sales less marketplace fees, both without VAT. It is not a profit: product costs and your own expenses are not taken off. Reimbursements, penalties and reserves are apart, in the bridge below."
                {...card(data.contribution_after_marketplace_costs)}
              />
              <KpiCard
                title="Expected Payout" caption="Same as Net Payout in Analytics"
                info="Everything on the statements, with VAT, reserves and adjustments, and without held rows. Compare it with your bank on the Payouts page."
                {...card(data.expected_payout)}
              />
              {expenseCard}
            </div>
            <div className="grid gap-4 xl:grid-cols-5">
              <div className="min-w-0 xl:col-span-3 [&>section]:h-full">
                <PerformanceChart points={data.points} areMonths={data.points_are_months} />
              </div>
              <div className="min-w-0 xl:col-span-2 [&>section]:h-full"><PayoutBridge steps={data.payout_bridge} /></div>
            </div>
          </>
        )}
        <AdvisorFlags compact />
      </div>
    </InCurrency>
  );
}
