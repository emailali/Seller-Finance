"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useCallback, useState } from "react";
import { useFilters } from "@/components/layout/filters-provider";
import { Card } from "@/components/shared/card";
import { useCurrency } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { useAsync } from "@/hooks/use-async";
import { api } from "@/lib/api";
import { flagText } from "@/lib/overview";
import type { AdvisorFlag } from "@/lib/types";
import { cn } from "@/lib/utils";

const FIRST = 8;

/** Everything that stands between the reports and a confirmed figure, for the range and marketplace on screen. */
export function AdvisorFlags({ compact = false }: { compact?: boolean }) {
  const { period: { from, to }, marketplace, asked } = useFilters();
  const load = useCallback(() => api.listAdvisorFlags({ from, to, marketplace, currency: asked }), [from, to, marketplace, asked]);
  const { data: flags, error, loading, retry } = useAsync(load);
  const [showsAll, setShowsAll] = useState(!compact);
  const shown = showsAll ? flags : flags?.slice(0, FIRST);
  const more = (flags?.length ?? 0) - (shown?.length ?? 0);

  return (
    <Card aria-labelledby="flags-title" aria-busy={loading} className={cn("transition-opacity", loading && flags && "opacity-60")}>
      <div className="flex items-start justify-between gap-2">
        <div>
          <h2 id="flags-title" className="font-semibold">Advisor Flags</h2>
          <p className="text-xs text-muted-foreground">What keeps the figures of this range from being confirmed</p>
        </div>
        {compact && (
          <Link href="/advisor" className="inline-flex min-h-6 shrink-0 items-center text-xs font-medium whitespace-nowrap text-primary-ink underline-offset-4 hover:underline">
            View all
          </Link>
        )}
      </div>
      {error ? (
        <div role="alert" className="mt-4 text-sm">
          <p>Flags could not be loaded. {error}</p>
          <Button variant="outline" size="sm" className="mt-3" onClick={retry}>Try again</Button>
        </div>
      ) : !shown ? (
        <p className="mt-4 text-sm text-muted-foreground">{loading ? "Loading flags…" : "Not available yet."}</p>
      ) : shown.length === 0 ? (
        <p className="mt-4 text-sm text-muted-foreground">Nothing in this range needs your review.</p>
      ) : (
        <ul className={cn("mt-3 grid gap-px overflow-hidden rounded-lg border bg-border", shown.length > 1 && "lg:grid-cols-2")}>
          {shown.map((flag) => <Row key={`${flag.kind} ${flag.check}`} flag={flag} />)}
          {/* Keeps the last cell of an odd list from showing the colour of the lines. */}
          {shown.length > 1 && shown.length % 2 === 1 && <li aria-hidden className="bg-card max-lg:hidden" />}
        </ul>
      )}
      {more > 0 && (
        <Button variant="outline" size="sm" className="mt-3" onClick={() => setShowsAll(true)}>Show {more} more</Button>
      )}
    </Card>
  );
}

function Row({ flag }: { flag: AdvisorFlag }) {
  const { badge, title, detail, action } = flagText(flag, useCurrency());
  return (
    <li className="min-w-0 bg-card px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <StatusBadge status={flag.status} label={badge} />
        {action && (
          <Link
            href={action.href} aria-label={`${action.label}: ${title}`}
            className="inline-flex min-h-6 shrink-0 items-center gap-1 rounded-sm text-xs font-medium text-primary-ink underline-offset-4 hover:underline"
          >
            {action.label} <ArrowRight className="size-3.5" aria-hidden />
          </Link>
        )}
      </div>
      <p className="mt-1.5 text-sm font-medium tabular-nums">{title}</p>
      <p className="mt-0.5 text-xs break-words text-muted-foreground tabular-nums">{detail}</p>
    </li>
  );
}
