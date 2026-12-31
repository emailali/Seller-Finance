"use client";

import { createContext, useContext } from "react";
import { formatAmount, type DecimalString } from "@/lib/money";
import type { CurrencyCode } from "@/lib/types";
import { cn } from "@/lib/utils";

const CurrencyContext = createContext<CurrencyCode | null>(null);

/** The currency of every amount below. Set it from the data that the amounts come from. */
export function InCurrency({ code, children }: { code: CurrencyCode | null; children: React.ReactNode }) {
  return <CurrencyContext value={code}>{children}</CurrencyContext>;
}

/** Of the amounts around this. Null where nobody said it, and then no currency is shown. */
export const useCurrency = () => useContext(CurrencyContext);

/** The code by itself, for a heading. */
export const Currency = () => useCurrency() ?? "Currency not stated";

/** A label such as "Amount (USD)". */
export function useInCurrency() {
  const code = useCurrency();
  return (label: string) => (code ? `${label} (${code})` : label);
}

interface MoneyProps {
  value: DecimalString;
  /** Hide the currency where a column header or heading already states it. */
  currency?: boolean;
  className?: string;
}

export function Money({ value, currency = true, className }: MoneyProps) {
  const code = useCurrency();
  return (
    <data value={value} className={cn("num whitespace-nowrap", className)}>
      {currency && code && <span className="mr-1.5 text-[0.72em] font-normal text-muted-foreground">{code}</span>}
      {formatAmount(value)}
    </data>
  );
}
