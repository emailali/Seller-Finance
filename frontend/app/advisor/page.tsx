import type { Metadata } from "next";
import { AdvisorFlags } from "@/components/dashboard/advisor-flags";
import { isMockApi } from "@/lib/api";

export const metadata: Metadata = { title: "Advisor & Review" };

export default function AdvisorPage() {
  return (
    <div className="max-w-3xl">
      <p className="mb-4 text-xs text-muted-foreground">
        {isMockApi && "Sample flags. "}Review tools for each flag are not built yet.
      </p>
      <AdvisorFlags />
    </div>
  );
}
