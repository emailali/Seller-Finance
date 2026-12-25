import { GitCompareArrows, PencilLine, RefreshCw } from "lucide-react";
import { StatusBadge } from "@/components/shared/status-badge";
import { Tag } from "@/components/shared/tag";
import { rowsText } from "@/lib/analytics";
import type { OrderItem } from "@/lib/types";

/** What stands between the reports and these figures. Always in sight. */
export function OrderMarks({ item }: { item: OrderItem }) {
  if (!item.held_rows && !item.manual_rows && !item.is_rebuilt && !item.has_conflict && !item.is_partly_refunded) return null;
  return (
    <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
      {item.held_rows > 0 && <StatusBadge status="estimated" label={`${rowsText(item.held_rows)} held`} />}
      {item.has_conflict && <Tag icon={GitCompareArrows}>Your decision over the report</Tag>}
      {item.manual_rows > 0 && <Tag icon={PencilLine}>{rowsText(item.manual_rows)} by hand</Tag>}
      {item.is_rebuilt && <Tag icon={RefreshCw}>Rebuilt</Tag>}
      {item.is_partly_refunded && <span className="text-xs text-muted-foreground">Refunded in part</span>}
    </span>
  );
}
