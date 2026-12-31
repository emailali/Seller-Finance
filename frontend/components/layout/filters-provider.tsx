"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { InCurrency } from "@/components/shared/money";
import { useAsync } from "@/hooks/use-async";
import { api } from "@/lib/api";
import { resolvePreset, todayInUae, type Period, type PeriodPreset } from "@/lib/period";
import type { Currencies, CurrencyCode, Marketplace } from "@/lib/types";

interface Filters {
  /** The current UAE date. Moves on at midnight, also in a tab left open. */
  today: string;
  preset: PeriodPreset;
  setPreset: (preset: PeriodPreset) => void;
  period: Period;
  setCustomPeriod: (period: Period) => void;
  marketplace: Marketplace;
  setMarketplace: (marketplace: Marketplace) => void;
  /** What the pages ask for. Undefined until somebody chose one, and then the server decides. */
  asked: CurrencyCode | undefined;
  /** What the pages show. Null until it is known. */
  currency: CurrencyCode | null;
  /** Everything that something is saved in. */
  saved: Currencies["saved"];
  /** Shows the whole dashboard in this currency. Also for one that was saved in just now. */
  showCurrency: (currency: CurrencyCode) => void;
  /** After something saved was taken away: the server says again which currency there is to show. */
  forgetCurrency: () => void;
}

const FiltersContext = createContext<Filters | null>(null);

/** Lives above the pages, so filters survive navigation. */
export function FiltersProvider({ children }: { children: React.ReactNode }) {
  const [preset, choosePreset] = useState<PeriodPreset>("this-month");
  const [custom, setCustomPeriod] = useState<Period | null>(null);
  const [marketplace, setMarketplace] = useState<Marketplace>("all");

  const [asked, setAsked] = useState<CurrencyCode>();
  const { data: currencies, retry: reloadCurrencies } = useAsync(useCallback(() => api.getCurrencies(), []));
  const currency = asked ?? currencies?.current ?? null;

  const [today, setToday] = useState(todayInUae);
  useEffect(() => {
    const refresh = () => setToday(todayInUae());
    const timer = setInterval(refresh, 60_000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, []);

  const { from, to } =
    preset === "custom" && custom
      ? custom
      : resolvePreset(preset === "custom" ? "this-month" : preset, today);

  const value = useMemo<Filters>(
    () => ({
      today,
      preset,
      setPreset: (next) => {
        // Custom starts from the range already on screen.
        if (next === "custom") setCustomPeriod({ from, to });
        choosePreset(next);
      },
      period: { from, to },
      setCustomPeriod,
      marketplace,
      setMarketplace,
      asked,
      currency,
      saved: currencies?.saved ?? [],
      showCurrency: (next) => {
        setAsked(next);
        reloadCurrencies();
      },
      forgetCurrency: () => {
        setAsked(undefined);
        reloadCurrencies();
      },
    }),
    [today, preset, from, to, marketplace, asked, currency, currencies, reloadCurrencies],
  );
  return <FiltersContext value={value}><InCurrency code={currency}>{children}</InCurrency></FiltersContext>;
}

export function useFilters() {
  const filters = useContext(FiltersContext);
  if (!filters) throw new Error("useFilters needs a FiltersProvider above it.");
  return filters;
}
