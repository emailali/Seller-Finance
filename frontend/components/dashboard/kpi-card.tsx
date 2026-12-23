import { Card } from "@/components/shared/card";
import { Money } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { isNegative } from "@/lib/money";
import type { Metric } from "@/lib/types";
import { cn } from "@/lib/utils";

interface KpiCardProps {
  title: string;
  caption?: string;
  /** Null while the figure is unavailable; `emptyText` says why. */
  metric: Metric | null;
  emptyText?: string;
  primary?: boolean;
}

export function KpiCard({ title, caption, metric, emptyText, primary }: KpiCardProps) {
  return (
    <Card className={cn("flex flex-col", primary && "border-primary/50 bg-linear-to-b from-primary-tint to-transparent")}>
      {/* Fixed height keeps the four figures on one line when a title wraps. */}
      <div className="sm:min-h-14">
        <h2 className="text-sm font-medium">{title}</h2>
        {caption && <p className="text-xs text-muted-foreground">{caption}</p>}
      </div>
      <div className="mt-3 mb-4">
        {metric ? (
          <Money
            value={metric.amount}
            className={cn("text-2xl tracking-tight", primary ? "font-bold" : "font-semibold")}
          />
        ) : (
          <p className="text-sm leading-8 text-muted-foreground">{emptyText}</p>
        )}
      </div>
      {metric && (
        <div className="mt-auto">
          <div className="flex flex-wrap gap-1">
            <StatusBadge status={metric.status} />
            {isNegative(metric.amount) && <StatusBadge status="discrepancy" label="Negative" />}
          </div>
          <p className="mt-1.5 text-xs text-muted-foreground">{metric.status_note}</p>
        </div>
      )}
    </Card>
  );
}
