"use client";

import { LayoutGroup, motion } from "framer-motion";
import { Calculator, Mail } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { AppContact } from "@/components/contact/app-contact";
import { useExpenses } from "@/components/expenses/expense-provider";
import { BrandMark } from "@/components/shared/brand-mark";
import { BRAND, isActive, NAV_LINKS } from "@/lib/navigation";
import { cn } from "@/lib/utils";
import { AccountMenu } from "./account-menu";
import { PrivacyDialog } from "./privacy-dialog";
import { useFilters } from "./filters-provider";
import { ThemeToggle } from "./theme-toggle";

export const navItemClass =
  "relative flex h-9 w-full items-center gap-2.5 rounded-lg px-2.5 text-left text-sm font-medium text-muted-foreground transition-colors hover:bg-subtle hover:text-foreground";

interface SidebarNavProps {
  /** Keeps the desktop and mobile pills from animating into each other. */
  id: string;
  onNavigate?: () => void;
}

export function SidebarNav({ id, onNavigate }: SidebarNavProps) {
  const pathname = usePathname();
  const { drawerOpen, openDrawer } = useExpenses();
  const { currency } = useFilters();

  const links = NAV_LINKS.map(({ href, label, icon: Icon }) => {
    const active = isActive(pathname, href);
    return (
      <li key={href}>
        <Link
          href={href}
          onClick={onNavigate}
          aria-current={active ? "page" : undefined}
          className={cn(navItemClass, active && "text-primary-ink hover:text-primary-ink")}
        >
          {active && (
            <motion.span
              layoutId="sidebar-active-pill"
              className="absolute inset-0 rounded-lg border border-primary/25 bg-primary-tint"
              transition={{ type: "spring", stiffness: 420, damping: 34 }}
            />
          )}
          <Icon className="relative size-4 shrink-0" aria-hidden />
          <span className="relative truncate">{label}</span>
        </Link>
      </li>
    );
  });

  const calculator = (
    <li key="expense-calculator">
      <button
        type="button"
        aria-haspopup="dialog"
        aria-expanded={drawerOpen}
        onClick={() => {
          onNavigate?.();
          openDrawer();
        }}
        className={navItemClass}
      >
        <Calculator className="size-4 shrink-0" aria-hidden />
        Expense Calculator
      </button>
    </li>
  );

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-16 shrink-0 items-center gap-2.5 border-b px-4">
        <BrandMark />
        <div>
          <p className="text-sm leading-tight font-semibold">{BRAND}</p>
          <p className="num text-[11px] text-muted-foreground">UAE{currency && ` • ${currency}`}</p>
        </div>
      </div>

      <nav aria-label="Main" className="flex-1 overflow-y-auto p-3">
        <LayoutGroup id={id}>
          <ul className="space-y-1">
            {links.slice(0, -1)}
            {calculator}
            {links.at(-1)}
          </ul>
        </LayoutGroup>
      </nav>

      <div className="space-y-1 border-t p-3">
        <ThemeToggle />
        <AppContact>
          <button type="button" className={navItemClass}><Mail className="size-4" aria-hidden /> Contact us</button>
        </AppContact>
        <PrivacyDialog />
        <AccountMenu />
      </div>
    </div>
  );
}
