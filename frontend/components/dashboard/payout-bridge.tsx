import { Info } from "lucide-react";
import { Card } from "@/components/shared/card";
import { Money } from "@/components/shared/money";
import type { BridgeLine } from "@/lib/types";
import { cn } from "@/lib/utils";

export function PayoutBridge({ lines }: { lines: BridgeLine[] }) {
  return (
    <Card aria-labelledby="bridge-title">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 id="bridge-title" className="font-semibold">Profit-to-Payout Bridge</h2>
          <p className="text-xs text-muted-foreground">Why the payout differs from your contribution</p>
        </div>
        <p className="inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs font-medium">
          <Info className="size-3.5" aria-hidden /> Explanation only — not proof of profit
        </p>
      </div>
      <dl className="mt-4 text-sm">
        {lines.map((line) => (
          <div
            key={line.key}
            className={cn(
              "flex items-baseline justify-between gap-4 border-t py-2.5 first:border-t-0",
              line.kind === "total" && "border-foreground/30 pb-0 font-semibold",
            )}
          >
            <dt className={cn(line.kind === "adjustment" && "pl-4 text-muted-foreground")}>{line.label}</dt>
            <dd>
              {line.kind === "adjustment" && !line.amount.startsWith("-") && <span className="num">+</span>}
              <Money value={line.amount} currency={line.kind !== "adjustment"} />
            </dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
