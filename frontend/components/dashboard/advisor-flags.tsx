"use client";

import Link from "next/link";
import { useCallback } from "react";
import { useFilters } from "@/components/layout/filters-provider";
import { Card } from "@/components/shared/card";
import { StatusBadge } from "@/components/shared/status-badge";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { useAsync } from "@/hooks/use-async";
import { api } from "@/lib/api";

const BADGE = {
  missing_cogs: "Missing COGS",
  unconfirmed_payout: "Unconfirmed",
  quarantined_lines: "Quarantined",
} as const;

export function AdvisorFlags({ compact = false }: { compact?: boolean }) {
  const { marketplace } = useFilters();
  const load = useCallback(() => api.listAdvisorFlags(marketplace), [marketplace]);
  const { data: flags, error, loading, retry } = useAsync(load);

  return (
    <Card aria-labelledby="flags-title">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h2 id="flags-title" className="font-semibold">Advisor Flags</h2>
          <p className="text-xs text-muted-foreground">Fix these to make the figures more certain</p>
        </div>
        {compact && (
          <Link href="/advisor" className="text-xs font-medium text-primary-ink underline-offset-4 hover:underline">
            View all
          </Link>
        )}
      </div>
      {error ? (
        <div className="mt-4 text-sm">
          <p>Flags could not be loaded. {error}</p>
          <Button variant="outline" size="sm" className="mt-3" onClick={retry}>Try again</Button>
        </div>
      ) : !flags ? (
        <p className="mt-4 text-sm text-muted-foreground">
          {loading ? "Loading flags…" : "Not available yet. The checks that use your uploads are still being built."}
        </p>
      ) : flags.length === 0 ? (
        <p className="mt-4 text-sm text-muted-foreground">Nothing needs your review.</p>
      ) : (
        <ul className="mt-2 divide-y">
          {flags.map((flag) => (
            <li key={flag.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3 last:pb-0">
              <div className="min-w-56 flex-1">
                <StatusBadge status={flag.status} label={BADGE[flag.kind]} />
                <p className="mt-1.5 text-sm font-medium">{flag.title}</p>
                <p className="text-xs text-muted-foreground">{flag.detail}</p>
              </div>
              {(compact || flag.action_href !== "/advisor") && (
                <TactileButton href={flag.action_href} variant="outline" size="sm">
                  {flag.action_label}
                </TactileButton>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
