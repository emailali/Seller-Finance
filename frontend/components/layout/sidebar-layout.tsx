"use client";

import { Mail } from "lucide-react";
import { useState } from "react";
import { AppContact } from "@/components/contact/app-contact";
import { ExpenseCalculatorDrawer } from "@/components/expenses/expense-calculator-drawer";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Header } from "./header";
import { SidebarNav } from "./sidebar-nav";

export function SidebarLayout({ children }: { children: React.ReactNode }) {
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <>
      <a
        href="#main"
        className="fixed top-2 left-2 z-[60] -translate-y-16 rounded-md bg-primary px-3 py-2 text-sm font-medium text-primary-foreground focus:translate-y-0"
      >
        Skip to content
      </a>

      <aside className="fixed inset-y-0 left-0 z-40 hidden w-60 border-r bg-card lg:block">
        <SidebarNav id="desktop" />
      </aside>

      <Sheet open={menuOpen} onOpenChange={setMenuOpen}>
        <SheetContent side="left" className="w-72 bg-card p-0 lg:hidden">
          <SheetTitle className="sr-only">Menu</SheetTitle>
          <SheetDescription className="sr-only">Pages and workspace settings</SheetDescription>
          <SidebarNav id="mobile" onNavigate={() => setMenuOpen(false)} />
        </SheetContent>
      </Sheet>

      <div className="lg:pl-60">
        <Header onOpenMenu={() => setMenuOpen(true)} />
        <main id="main" tabIndex={-1} className="mx-auto max-w-[1440px] p-4 outline-none md:p-6">
          {children}
        </main>
        <footer className="mx-auto flex max-w-[1440px] flex-wrap items-center gap-x-3 gap-y-1 px-4 pb-6 text-xs text-muted-foreground md:px-6">
          Something here looks wrong or unclear?
          <AppContact>
            <Button variant="link" size="xs" className="px-0 text-primary-ink underline">
              <Mail aria-hidden /> Ask about this page
            </Button>
          </AppContact>
        </footer>
      </div>

      <ExpenseCalculatorDrawer />
    </>
  );
}
