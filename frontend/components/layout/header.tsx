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

  // `contents` lets both rows stick on desktop, and only the first on phones.
  return (
    <header className="contents">
      <div className="sticky top-0 z-30 flex h-16 items-center gap-2 border-b bg-background px-4 md:border-b-0 md:px-6">
        <Button variant="ghost" size="icon" className="-ml-2 lg:hidden" aria-label="Open menu" onClick={onOpenMenu}>
          <Menu />
        </Button>
        <h1 className="mr-auto truncate text-lg font-semibold tracking-tight">{title}</h1>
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
      <div className="z-20 flex flex-wrap items-center gap-2 border-b bg-background px-4 py-3 md:sticky md:top-16 md:px-6 md:pt-0">
        <Segmented
          label="Date range" value={preset} onValueChange={setPreset} options={PRESETS}
          className="max-sm:w-full"
        />
        {preset === "custom" && <CustomPeriod />}
        <Segmented
          label="Marketplace" value={marketplace} onValueChange={setMarketplace} options={MARKETPLACES}
          className="max-sm:flex-1 sm:ml-auto"
        />
        <ExportMenu />
      </div>
    </header>
  );
}
