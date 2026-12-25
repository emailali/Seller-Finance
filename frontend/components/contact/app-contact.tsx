"use client";

import { usePathname } from "next/navigation";
import { useFilters } from "@/components/layout/filters-provider";
import { isActive, NAV_LINKS } from "@/lib/navigation";
import { formatPeriod } from "@/lib/period";
import { MARKETPLACE_LABEL } from "@/lib/types";
import { ContactDrawer } from "./contact-drawer";

/** Names the page and its filters, so nobody has to describe them. It never puts a figure in the message. */
export function AppContact({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { period, marketplace } = useFilters();
  const page = NAV_LINKS.find(({ href }) => isActive(pathname, href));
  const source = page && page.href !== "/" ? page.href.slice(1) : "overview";
  return (
    <ContactDrawer
      source={source}
      notes={`About: ${page?.title ?? "Overview"}, ${formatPeriod(period)}, ${MARKETPLACE_LABEL[marketplace]}\n\n`}
    >
      {children}
    </ContactDrawer>
  );
}
