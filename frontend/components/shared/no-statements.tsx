"use client";

import Link from "next/link";
import { useFilters } from "@/components/layout/filters-provider";
import { useCurrency } from "@/components/shared/money";
import { Card } from "@/components/shared/card";
import { Button } from "@/components/ui/button";
import { formatDate, startOfMonth } from "@/lib/period";

/** In place of the figures. A zero would look like a result. */
export function NoStatements({ latest }: { latest: string | null }) {
  const { setPreset, setCustomPeriod, saved } = useFilters();
  const currency = useCurrency();
  // With reports in another currency, "none yet" would be wrong
  const others = saved.some((item) => item.currency !== currency && item.reports > 0);

  function showLatest(day: string) {
    setPreset("custom");
    setCustomPeriod({ from: startOfMonth(day), to: day });
  }

  return (
    <Card className="grid place-items-center px-6 py-16 text-center">
      <h2 className="font-semibold">{latest ? "No statement ended in this range" : others ? `No statements in ${currency} yet` : "No statements yet"}</h2>
      <p className="mt-1 max-w-md text-sm text-muted-foreground">
        {latest
          ? <>A statement counts on the day it ends. Your latest one ended on <span className="num">{formatDate(latest)}</span>.</>
          : "Upload an Amazon.ae or Noon report and confirm it. Its sales, fees and payout then appear here."}
      </p>
      {latest
        ? <Button className="mt-4 hover:bg-primary-hover" onClick={() => showLatest(latest)}>Show that month</Button>
        : <Button asChild className="mt-4 hover:bg-primary-hover"><Link href="/uploads">Upload a report</Link></Button>}
    </Card>
  );
}
