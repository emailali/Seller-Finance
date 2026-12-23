"use client";

import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { resolvePreset, todayInUae, type Period, type PeriodPreset } from "@/lib/period";
import type { Marketplace } from "@/lib/types";

interface Filters {
  /** The current UAE date. Moves on at midnight, also in a tab left open. */
  today: string;
  preset: PeriodPreset;
  setPreset: (preset: PeriodPreset) => void;
  period: Period;
  setCustomPeriod: (period: Period) => void;
  marketplace: Marketplace;
  setMarketplace: (marketplace: Marketplace) => void;
}

const FiltersContext = createContext<Filters | null>(null);

/** Lives above the pages, so filters survive navigation. */
export function FiltersProvider({ children }: { children: React.ReactNode }) {
  const [preset, choosePreset] = useState<PeriodPreset>("this-month");
  const [custom, setCustomPeriod] = useState<Period | null>(null);
  const [marketplace, setMarketplace] = useState<Marketplace>("all");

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
    }),
    [today, preset, from, to, marketplace],
  );
  return <FiltersContext value={value}>{children}</FiltersContext>;
}

export function useFilters() {
  const filters = useContext(FiltersContext);
  if (!filters) throw new Error("useFilters needs a FiltersProvider above it.");
  return filters;
}
