"use client";

import { CurrencySelect } from "@/components/shared/currency-select";
import { Segmented } from "@/components/shared/segmented";
import { useFilters } from "./filters-provider";

/** Which currency every page shows. There is nothing to choose with one, and amounts of two are never on one page. */
export function CurrencyChoice() {
  const { currency, saved, showCurrency } = useFilters();
  const codes = [...new Set([...saved.map((item) => item.currency), ...(currency ? [currency] : [])])];
  if (!currency || codes.length < 2) return null;
  if (codes.length > 3)
    return <CurrencySelect aria-label="Currency" value={currency} onValueChange={showCurrency} only={codes} className="h-8 w-24" />;
  return <Segmented label="Currency" value={currency} onValueChange={showCurrency} options={codes.map((code) => ({ value: code, label: code }))} />;
}
