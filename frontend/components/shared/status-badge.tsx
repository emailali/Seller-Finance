import {
  BadgeCheck, CircleCheck, CircleDashed, Gauge, TriangleAlert, type LucideIcon,
} from "lucide-react";
import type { DataStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const STATUS: Record<DataStatus, { label: string; icon: LucideIcon; box: string; mark: string }> = {
  matched: {
    label: "Matched to statement", icon: BadgeCheck, mark: "text-status-matched",
    box: "border-status-matched/40 bg-status-matched/12 text-status-matched-ink",
  },
  complete: {
    label: "Complete", icon: CircleCheck, mark: "text-status-complete",
    box: "border-status-complete/40 bg-status-complete/12 text-status-complete-ink",
  },
  estimated: {
    label: "Estimated", icon: Gauge, mark: "text-status-estimated",
    box: "border-status-estimated/40 bg-status-estimated/12 text-status-estimated-ink",
  },
  incomplete: {
    label: "Incomplete", icon: CircleDashed, mark: "text-status-incomplete",
    box: "border-dashed border-status-incomplete/70 bg-transparent text-status-incomplete-ink",
  },
  discrepancy: {
    label: "Discrepancy", icon: TriangleAlert, mark: "text-status-discrepancy",
    box: "border-status-discrepancy/40 bg-status-discrepancy/12 text-status-discrepancy-ink",
  },
};

interface StatusBadgeProps {
  status: DataStatus;
  /** Overrides the default wording, for example "Negative". */
  label?: string;
  className?: string;
}

/** Always renders icon + text, so status never depends on colour alone. */
export function StatusBadge({ status, label, className }: StatusBadgeProps) {
  const { icon: Icon, box, mark, label: defaultLabel } = STATUS[status];
  return (
    <span
      className={cn(
        "inline-flex w-fit shrink-0 items-center gap-1 rounded-md border px-1.5 py-0.5 text-xs font-medium whitespace-nowrap",
        box, className,
      )}
    >
      <Icon className={cn("size-3.5", mark)} aria-hidden />
      {label ?? defaultLabel}
    </span>
  );
}
