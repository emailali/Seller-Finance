import { Card } from "@/components/shared/card";
import { Range } from "@/components/shared/figure";
import { InfoTip } from "@/components/shared/info-tip";
import { BRIDGE_LABEL } from "@/lib/overview";
import type { BridgeStep } from "@/lib/types";
import { cn } from "@/lib/utils";

const isSum = ({ key }: BridgeStep) => key === "contribution" || key === "before_reserves" || key === "payout";

export function PayoutBridge({ steps }: { steps: BridgeStep[] }) {
  const isOpen = steps.some((step) => step.amount === null);
  return (
    <Card aria-labelledby="bridge-title" className="min-w-0">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 id="bridge-title" className="font-semibold">Profit-to-Payout Bridge</h2>
          <p className="text-xs text-muted-foreground">Why the payout differs from your contribution</p>
        </div>
        <div className="flex items-center gap-2">
          <p className="rounded-md border px-2 py-1 text-xs font-medium">Explanation only, not proof of profit</p>
          {isOpen && (
            <InfoTip about="the ranges in this bridge">
              <p>
                The reports do not say how much of some amounts is VAT. More VAT means less contribution, so the ranges move
                together and the payout stays exact.
              </p>
            </InfoTip>
          )}
        </div>
      </div>
      <dl className="mt-4 text-sm">
        {steps.map((step) => (
          <div
            key={step.key}
            className={cn(
              "flex items-baseline justify-between gap-4 border-t py-2.5 first:border-t-0",
              step.key === "before_reserves" && "font-medium",
              step.key === "payout" && "border-foreground/30 pb-0 font-semibold",
            )}
          >
            <dt className={cn("min-w-0", !isSum(step) && "pl-4 text-muted-foreground")}>{BRIDGE_LABEL[step.key]}</dt>
            <dd className="text-right"><Range value={step} currency={isSum(step)} plus={!isSum(step)} /></dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
