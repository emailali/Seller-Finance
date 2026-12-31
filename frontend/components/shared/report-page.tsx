"use client";

import { useCallback } from "react";
import { useFilters } from "@/components/layout/filters-provider";
import { Card } from "@/components/shared/card";
import { InCurrency } from "@/components/shared/money";
import { NoStatements } from "@/components/shared/no-statements";
import { Button } from "@/components/ui/button";
import { useAsync } from "@/hooks/use-async";
import type { ReportQuery } from "@/lib/api";
import { formatPeriod, type Period } from "@/lib/period";
import { MARKETPLACE_LABEL, type CurrencyCode, type Marketplace } from "@/lib/types";
import { cn } from "@/lib/utils";

interface Report {
  period: Period;
  marketplace: Marketplace;
  currency: CurrencyCode;
  latest_statement_on: string | null;
}

interface ReportPageProps<T extends Report> {
  /** Must not change between renders. */
  load: (query: ReportQuery) => Promise<T | null>;
  /** For the texts, such as "payouts". */
  what: string;
  isEmpty: (data: T) => boolean;
  children: (data: T, reload: () => void) => React.ReactNode;
}

/** What every page about a date range has in common: loading, a failure, no data, and the dates of what is shown. */
export function ReportPage<T extends Report>({ load, what, isEmpty, children }: ReportPageProps<T>) {
  const { period: { from, to }, marketplace, asked } = useFilters();
  const { data, error, loading, retry } = useAsync(
    useCallback(() => load({ from, to, marketplace, currency: asked }), [load, from, to, marketplace, asked]),
  );
  if (error)
    return (
      <Card role="alert" className="max-w-2xl">
        <h2 className="font-semibold">The {what} could not be loaded</h2>
        <p className="mt-1 text-sm text-muted-foreground">{error}</p>
        <Button variant="outline" className="mt-4" onClick={retry}>Try again</Button>
      </Card>
    );
  if (!data && loading)
    return (
      <div aria-busy="true" className="space-y-4">
        <span className="sr-only">Loading {what}</span>
        {["h-32", "h-96"].map((height) => (
          <div key={height} aria-hidden className={cn("animate-pulse rounded-xl border bg-card motion-reduce:animate-none", height)} />
        ))}
      </div>
    );
  if (!data)
    return (
      <Card className="max-w-2xl">
        <h2 className="font-semibold">This page needs saved statements</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          This version runs on sample data in your browser, or its server is older than this page. No figures are made up in their place.
        </p>
      </Card>
    );
  // The earlier figures stay up, dimmed and with their own dates, until the new ones arrive
  const isOld = data.period.from !== from || data.period.to !== to || data.marketplace !== marketplace
    || (asked !== undefined && data.currency !== asked);
  return (
    <div aria-busy={loading} className={cn("space-y-4 transition-opacity", isOld && "opacity-60")}>
      <p role="status" className="text-xs text-muted-foreground">
        <span className="num">{formatPeriod(data.period)}</span>, {MARKETPLACE_LABEL[data.marketplace]}, in {data.currency}
        {loading && ". Updating…"}
      </p>
      <InCurrency code={data.currency}>
        {isEmpty(data) ? <NoStatements latest={data.latest_statement_on} /> : children(data, retry)}
      </InCurrency>
    </div>
  );
}
