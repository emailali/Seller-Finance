"use client";

import { MotionConfig } from "framer-motion";
import { Suspense } from "react";
import { ExpenseProvider } from "@/components/expenses/expense-provider";
import { FiltersProvider } from "@/components/layout/filters-provider";
import { SessionProvider } from "@/components/session/session-provider";

/** What the pages behind the sign-in need. The public page has none of it. */
export function Providers({ children }: { children: React.ReactNode }) {
  // The date range depends on today, so it renders per visit, not at build time.
  return (
    <MotionConfig reducedMotion="user">
      <Suspense fallback={<ShellFallback />}>
        <SessionProvider fallback={<ShellFallback />}>
          <FiltersProvider>
            <ExpenseProvider>{children}</ExpenseProvider>
          </FiltersProvider>
        </SessionProvider>
      </Suspense>
    </MotionConfig>
  );
}

function ShellFallback() {
  return (
    <div aria-busy="true">
      <span className="sr-only">Loading</span>
      <div className="fixed inset-y-0 left-0 hidden w-60 border-r bg-card lg:block" />
      <div className="h-16 border-b lg:pl-60" />
    </div>
  );
}
