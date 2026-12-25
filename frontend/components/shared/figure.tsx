import { formatAmount } from "@/lib/money";
import type { Between } from "@/lib/types";
import { Money } from "./money";

const isExact = ({ lowest, highest }: Between) => lowest === highest;

/** One amount, or both ends of a range. Never something between them. */
export function Range({ value, currency = true, plus }: {
  value: Between; currency?: boolean;
  /** Shows a plus sign, where a step can go either way. */
  plus?: boolean;
}) {
  const sign = (amount: string) => plus && !amount.startsWith("-") && <span className="num">+</span>;
  if (isExact(value)) return <>{sign(value.lowest)}<Money value={value.lowest} currency={currency} /></>;
  return (
    <span className="inline-flex flex-wrap items-baseline justify-end gap-x-1.5">
      <span>{sign(value.lowest)}<Money value={value.lowest} currency={currency} /></span>
      <span className="whitespace-nowrap">
        <span className="mr-1.5 text-[0.8em] font-normal text-muted-foreground">to</span>
        {sign(value.highest)}<Money value={value.highest} currency={false} />
      </span>
    </span>
  );
}

/** As large as the card allows, so that a long amount shrinks and is never cut. A mono figure is 0.6em wide. */
export const heroSize = (figures: number, em = 0) => ({ fontSize: `min(1.75rem, ${(100 / (figures * 0.6 + em)).toFixed(2)}cqi)` });

/** Needs a parent with `@container`. */
export const HeroMoney = ({ value }: { value: string }) => (
  <span style={heroSize(formatAmount(value).length, 1.8)}><Money value={value} /></span>
);

/** The two ends stand under each other, so that both stay large enough to read. */
export function HeroFigure({ value }: { value: Between }) {
  if (isExact(value)) return <HeroMoney value={value.lowest} />;
  const width = Math.max(formatAmount(value.lowest).length, formatAmount(value.highest).length);
  return (
    <span className="grid gap-1" style={{ fontSize: `min(1.25rem, ${(100 / (width * 0.6 + 3)).toFixed(2)}cqi)` }}>
      <span><Money value={value.lowest} /></span>
      <span>
        <span className="mr-1.5 inline-block text-[0.72em] font-normal text-muted-foreground">to</span>
        <Money value={value.highest} currency={false} />
      </span>
    </span>
  );
}
