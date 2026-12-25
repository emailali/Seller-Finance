import { Card } from "@/components/shared/card";
import { HeroFigure } from "@/components/shared/figure";
import { InfoTip } from "@/components/shared/info-tip";
import { StatusBadge } from "@/components/shared/status-badge";
import { isNegative } from "@/lib/money";
import type { Between, DataStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

interface KpiCardProps {
  title: string;
  caption: string;
  /** What the figure is, and what it is not. */
  info: string;
  /** Null while the figure is unavailable; `emptyText` says why. */
  value: Between | null;
  status?: DataStatus;
  /** Why it has this status. The first is always in sight, and the others are one tap away. */
  notes?: string[];
  emptyText?: string;
  primary?: boolean;
}

export function KpiCard({ title, caption, info, value, status, notes = [], emptyText, primary }: KpiCardProps) {
  const [first, ...others] = notes;
  return (
    <Card
      aria-label={title}
      className={cn("flex min-w-0 flex-col p-3 sm:p-4", primary && "border-primary/50 bg-linear-to-b from-primary-tint to-transparent")}
    >
      {/* Fixed height keeps the figures on one line when a title wraps. */}
      <div className="min-h-18 sm:min-h-14">
        <div className="flex items-start justify-between gap-2">
          <h2 className="text-sm font-medium">{title}</h2>
          <InfoTip about={title}>
            <p>{info}</p>
            {others.map((note) => <p key={note} className="text-muted-foreground">{note}.</p>)}
          </InfoTip>
        </div>
        <p className="text-xs text-muted-foreground">{caption}</p>
      </div>
      <div className="@container mt-3 mb-3 flex h-14 items-center leading-none font-semibold tracking-tight">
        {value ? <HeroFigure value={value} /> : <p className="text-sm font-normal text-muted-foreground">{emptyText}</p>}
      </div>
      {value && (
        <div className="mt-auto">
          <div className="flex flex-wrap gap-1">
            {status && <StatusBadge status={status} />}
            {isNegative(value.highest)
              ? <StatusBadge status="discrepancy" label="Negative" />
              : isNegative(value.lowest) && <StatusBadge status="estimated" label="Could be negative" />}
          </div>
          {first && (
            <p className="mt-1.5 text-xs text-muted-foreground">
              {first}{others.length > 0 && <span className="whitespace-nowrap"> (+{others.length} more)</span>}
            </p>
          )}
        </div>
      )}
    </Card>
  );
}
