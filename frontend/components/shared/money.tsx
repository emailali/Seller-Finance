import { formatAmount, type DecimalString } from "@/lib/money";
import { cn } from "@/lib/utils";

interface MoneyProps {
  value: DecimalString;
  /** Hide "AED" where a column header or heading already states it. */
  currency?: boolean;
  className?: string;
}

export function Money({ value, currency = true, className }: MoneyProps) {
  return (
    <data value={value} className={cn("num whitespace-nowrap", className)}>
      {currency && <span className="mr-1.5 text-[0.72em] font-normal text-muted-foreground">AED</span>}
      {formatAmount(value)}
    </data>
  );
}
