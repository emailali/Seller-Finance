"use client";

import { AnimatePresence, motion } from "framer-motion";
import { Lock, X } from "lucide-react";
import { Dialog } from "radix-ui";
import { useRef, useState } from "react";
import { useFilters } from "@/components/layout/filters-provider";
import { useSession } from "@/components/session/session-provider";
import { InCurrency, Money } from "@/components/shared/money";
import { Segmented } from "@/components/shared/segmented";
import { Button } from "@/components/ui/button";
import { isMockApi } from "@/lib/api";
import { formatPeriod, isInPeriod } from "@/lib/period";
import type { DecimalString } from "@/lib/money";
import { ExpenseForm } from "./expense-form";
import { ExpenseList } from "./expense-list";
import { useExpenses } from "./expense-provider";

/** What just happened, announced to screen readers, with an optional way back. */
export interface Notice {
  text: React.ReactNode;
  isError?: boolean;
  action?: { label: string; run: () => void };
}

export function ExpenseCalculatorDrawer() {
  const { drawerOpen, openDrawer, closeDrawer } = useExpenses();
  const opener = useRef<Element | null>(null);

  return (
    <Dialog.Root open={drawerOpen} onOpenChange={(open) => (open ? openDrawer() : closeDrawer())}>
      <AnimatePresence>
        {drawerOpen && (
          <Dialog.Portal forceMount>
            <Dialog.Overlay asChild forceMount>
              <motion.div
                className="fixed inset-0 z-50 bg-overlay backdrop-blur-sm"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.2 }}
              />
            </Dialog.Overlay>
            <Dialog.Content
              asChild
              forceMount
              onOpenAutoFocus={() => {
                opener.current = document.activeElement;
              }}
              onCloseAutoFocus={(event) => {
                event.preventDefault();
                // The opener may be gone, for example inside the closed phone menu.
                const target = opener.current?.isConnected
                  ? opener.current
                  : document.getElementById("open-expense-calculator");
                if (target instanceof HTMLElement) target.focus({ preventScroll: true });
              }}
            >
              <motion.div
                className="fixed inset-y-0 right-0 z-50 flex w-full flex-col border-l bg-card shadow-2xl outline-none sm:w-[460px]"
                initial={{ x: "100%" }}
                animate={{ x: 0 }}
                exit={{ x: "100%" }}
                transition={{ type: "spring", stiffness: 360, damping: 38 }}
              >
                <DrawerInCurrency />
              </motion.div>
            </Dialog.Content>
          </Dialog.Portal>
        )}
      </AnimatePresence>
    </Dialog.Root>
  );
}

/** The amounts of the entries, which can still be those of the currency before while new ones load. */
function DrawerInCurrency() {
  return <InCurrency code={useExpenses().currency}><DrawerBody /></InCurrency>;
}

function DrawerBody() {
  const { entries, loadError, scope, setScope, periodTotals, allTotals } = useExpenses();
  const { period } = useFilters();
  const readOnly = useSession()?.organization.role === "viewer";
  const [notice, setNotice] = useState<Notice | null>(null);

  const ready = entries !== null && !loadError;
  const totals = loadError ? null : scope === "all" ? allTotals : periodTotals;
  // No total is shown until the server has sent it: a zero would read as a fact.
  const total = (value: DecimalString | undefined, className: string) =>
    value === undefined
      ? <span className="text-sm">{loadError ? "Not available" : "Loading"}</span>
      : <Money value={value} className={className} />;
  // Scheduled entries are listed whatever the dates on show, but never join an actual total.
  const upcoming = (entries ?? []).filter((e) => e.is_scheduled);
  const scoped = (entries ?? []).filter(
    (e) => !e.is_scheduled && (scope === "all" || isInPeriod(e.date, period)),
  );
  const upcomingCount = upcoming.filter((e) => e.treatment === "operating").length;
  const upcomingStock = upcoming.filter((e) => e.treatment === "excluded_inventory").length;
  const excludedCount = scoped.filter((e) => e.treatment === "excluded_inventory").length;

  return (
    <>
      <div className="flex items-start gap-3 border-b px-5 py-4">
        <div className="flex-1">
          <Dialog.Title className="font-semibold">Expense Calculator</Dialog.Title>
          <Dialog.Description className="mt-0.5 text-xs text-muted-foreground">
            Costs you pay outside Amazon.ae and Noon.
          </Dialog.Description>
        </div>
        <Dialog.Close asChild>
          <Button variant="ghost" size="icon-sm" aria-label="Close Expense Calculator">
            <X />
          </Button>
        </Dialog.Close>
      </div>

      <div className="flex-1 overflow-y-auto overscroll-contain">
        {readOnly ? (
          <p className="px-5 py-4 text-sm text-muted-foreground">Your role can view expenses but not change them.</p>
        ) : (
          <ExpenseForm onNotice={setNotice} />
        )}

        <div className="flex items-center justify-between gap-3 border-t px-5 pt-4 pb-1">
          <div>
            <h3 className="text-sm font-semibold">Entries</h3>
            <p className="num text-xs text-muted-foreground">
              {scope === "all" ? "All dates to today" : formatPeriod(period)}
            </p>
          </div>
          <Segmented
            label="Entries to show"
            value={scope}
            onValueChange={setScope}
            options={[
              { value: "period", label: "Selected dates" },
              { value: "all", label: "All dates" },
            ]}
          />
        </div>
        <ExpenseList entries={scoped} upcoming={upcoming} readOnly={readOnly} onNotice={setNotice} />
      </div>

      <div className="border-t bg-subtle/60 px-5 py-4">
        <div role="status" className="empty:hidden">
          {notice && (
            <div className="mb-3 flex items-center justify-between gap-3 rounded-lg border bg-card px-3 py-2 text-xs">
              <span className={notice.isError ? "text-status-discrepancy-ink" : undefined}>
                {notice.isError && "Error: "}
                {notice.text}
              </span>
              {notice.action && (
                <Button
                  variant="link" size="xs"
                  className="text-primary-ink underline"
                  onClick={() => {
                    setNotice(null);
                    notice.action?.run();
                  }}
                >
                  {notice.action.label}
                </Button>
              )}
            </div>
          )}
        </div>
        <dl className="space-y-1.5">
          <div className="flex items-baseline justify-between gap-3">
            <dt className="text-sm font-medium">Total Operating Expenses</dt>
            <dd>{total(totals?.actual_operating_total, "text-lg font-semibold")}</dd>
          </div>
          <div className="flex items-baseline justify-between gap-3 text-muted-foreground">
            <dt className="text-xs">
              Excluded Inventory Items{ready && <> (<span className="num">{excludedCount}</span>)</>}
            </dt>
            <dd>{total(totals?.actual_excluded_inventory_total, "text-sm")}</dd>
          </div>
        </dl>
        {ready && upcoming.length > 0 && (
          <dl className="mt-2 space-y-1.5 border-t border-dashed pt-2 text-muted-foreground">
            <div className="flex items-baseline justify-between gap-3">
              <dt className="text-xs">
                Upcoming Expenses, not counted above (<span className="num">{upcomingCount}</span>)
              </dt>
              <dd>{total(totals?.upcoming_operating_total, "text-sm")}</dd>
            </div>
            {upcomingStock > 0 && (
              <div className="flex items-baseline justify-between gap-3">
                <dt className="text-xs">Upcoming Inventory (<span className="num">{upcomingStock}</span>)</dt>
                <dd>{total(totals?.upcoming_excluded_inventory_total, "text-sm")}</dd>
              </div>
            )}
          </dl>
        )}
        <p className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
          <span className="inline-flex items-center gap-1 rounded-md border bg-card px-1.5 py-0.5 font-medium text-foreground">
            <Lock className="size-3" aria-hidden /> Private to your workspace
          </span>
          {isMockApi && "Saved in this browser for now. Anyone who uses it can see them."}
        </p>
      </div>
    </>
  );
}
