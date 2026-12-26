import type { Metadata } from "next";
import { Suspense } from "react";
import { UploadsPage } from "@/components/uploads/uploads-page";

export const metadata: Metadata = { title: "Uploads & Rebuild" };

// The browser reads the address, so that the page stays the same for everyone. scripts/page-csp.mjs needs that.
export default function Page() {
  return <Suspense><UploadsPage /></Suspense>;
}
