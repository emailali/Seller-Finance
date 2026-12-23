"use client";

import { useState } from "react";
import { Input } from "@/components/ui/input";
import { daysInPeriod, todayInUae } from "@/lib/period";
import { useFilters } from "./filters-provider";

function problemWith(from: string, to: string, today: string): string | null {
  if (!from || !to) return "Pick both dates.";
  if (from > to) return "The start date is after the end date.";
  if (to > today) return "The end date is in the future.";
  if (daysInPeriod({ from, to }) > 366) return "Pick a range of 12 months or less.";
  return null;
}

export function CustomPeriod() {
  const { period, setCustomPeriod } = useFilters();
  const [draft, setDraft] = useState(period);
  const today = todayInUae();
  const problem = problemWith(draft.from, draft.to, today);

  function change(next: typeof draft) {
    setDraft(next);
    if (!problemWith(next.from, next.to, today)) setCustomPeriod(next);
  }

  const field = (key: "from" | "to", label: string) => (
    <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
      {label}
      <Input
        type="date"
        max={today}
        value={draft[key]}
        onChange={(event) => change({ ...draft, [key]: event.target.value })}
        aria-invalid={problem !== null}
        aria-describedby={problem ? "custom-period-problem" : undefined}
        className="num h-8 w-36 text-xs md:text-xs"
      />
    </label>
  );

  return (
    <div role="group" aria-label="Custom date range" className="flex flex-wrap items-center gap-2">
      {field("from", "From")}
      {field("to", "To")}
      {problem && (
        <p id="custom-period-problem" role="alert" className="text-xs text-status-discrepancy-ink">
          {problem}
        </p>
      )}
    </div>
  );
}
