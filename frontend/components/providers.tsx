"use client";

import { MotionConfig } from "framer-motion";
import { ThemeProvider } from "next-themes";
import { Suspense } from "react";
import { ExpenseProvider } from "@/components/expenses/expense-provider";
import { FiltersProvider } from "@/components/layout/filters-provider";
import { SessionProvider } from "@/components/session/session-provider";

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider attribute="class" defaultTheme="dark" enableSystem={false} disableTransitionOnChange>
      <MotionConfig reducedMotion="user">
        {/* The date range depends on today, so it renders per visit, not at build time. */}
        <Suspense fallback={<ShellFallback />}>
          <SessionProvider fallback={<ShellFallback />}>
            <FiltersProvider>
              <ExpenseProvider>{children}</ExpenseProvider>
            </FiltersProvider>
          </SessionProvider>
        </Suspense>
      </MotionConfig>
    </ThemeProvider>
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
