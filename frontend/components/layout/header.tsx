"use client";

import { Calculator, Menu, UploadCloud } from "lucide-react";
import { usePathname } from "next/navigation";
import { useExpenses } from "@/components/expenses/expense-provider";
import { Segmented } from "@/components/shared/segmented";
import { TactileButton } from "@/components/shared/tactile-button";
import { Button } from "@/components/ui/button";
import { isMockApi } from "@/lib/api";
import { isActive, NAV_LINKS } from "@/lib/navigation";
import type { PeriodPreset } from "@/lib/period";
import type { Marketplace } from "@/lib/types";
import { cn } from "@/lib/utils";
import { CurrencyChoice } from "./currency-choice";
import { CustomPeriod } from "./custom-period";
import { ExportMenu } from "./export-menu";
import { useFilters } from "./filters-provider";

const PRESETS: { value: PeriodPreset; label: string }[] = [
  { value: "this-month", label: "This Month" },
  { value: "last-month", label: "Last Month" },
  { value: "last-90-days", label: "Last 90 Days" },
  { value: "custom", label: "Custom" },
];

const MARKETPLACES: { value: Marketplace; label: string }[] = [
  { value: "all", label: "All" },
  { value: "amazon_ae", label: "Amazon.ae" },
  { value: "noon", label: "Noon" },
];

export function Header({ onOpenMenu }: { onOpenMenu: () => void }) {
  const pathname = usePathname();
  const { preset, setPreset, marketplace, setMarketplace } = useFilters();
  const { drawerOpen, openDrawer } = useExpenses();
  const title = NAV_LINKS.find(({ href }) => isActive(pathname, href))?.title ?? "Page not found";

  // The list of uploads is for every date and marketplace, so filters above it would promise something they do not do.
  const hasFilters = !isActive(pathname, "/uploads");

  // `contents` lets both rows stick on desktop, and only the first on phones.
  return (
    <header className="contents">
      <div className={cn("sticky top-0 z-30 flex h-16 items-center gap-2 border-b bg-background px-4 md:px-6", hasFilters && "md:border-b-0")}>
        <Button variant="ghost" size="icon" className="-ml-2 lg:hidden" aria-label="Open menu" onClick={onOpenMenu}>
          <Menu />
        </Button>
        <h1 className="mr-auto line-clamp-2 text-base leading-tight font-semibold tracking-tight sm:text-lg">{title}</h1>
        {isMockApi && (
          <p className="shrink-0 rounded-md border border-dashed px-2 py-1 text-xs font-medium">Sample data</p>
        )}
        <TactileButton
          id="open-expense-calculator"
          variant="outline"
          onClick={openDrawer}
          aria-haspopup="dialog"
          aria-expanded={drawerOpen}
          aria-label="Expense Calculator"
        >
          <Calculator aria-hidden />
          <span className="hidden md:inline">Expense Calculator</span>
        </TactileButton>
        <TactileButton href="/uploads" className="hover:bg-primary-hover" aria-label="Upload / Rebuild">
          <UploadCloud aria-hidden />
          <span className="hidden sm:inline">Upload / Rebuild</span>
        </TactileButton>
      </div>
      {hasFilters && (
        <div className="z-20 flex flex-wrap items-center gap-2 border-b bg-background px-4 py-3 md:sticky md:top-16 md:px-6 md:pt-0">
          <Segmented
            label="Date range" value={preset} onValueChange={setPreset} options={PRESETS}
            className="max-sm:w-full"
          />
          {preset === "custom" && <CustomPeriod />}
          <div className="flex flex-wrap items-center gap-2 max-sm:w-full sm:ml-auto">
            <Segmented
              label="Marketplace" value={marketplace} onValueChange={setMarketplace} options={MARKETPLACES}
              className="max-sm:flex-1"
            />
            <CurrencyChoice />
            <ExportMenu />
          </div>
        </div>
      )}
    </header>
  );
}
