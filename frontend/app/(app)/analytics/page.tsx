import type { Metadata } from "next";
import { Suspense } from "react";
import { AnalyticsPage } from "@/components/analytics/analytics-page";

export const metadata: Metadata = { title: "Analytics" };

// The browser reads the address, so that the page stays the same for everyone. scripts/page-csp.mjs needs that.
export default function Page() {
  return <Suspense><AnalyticsPage /></Suspense>;
}
