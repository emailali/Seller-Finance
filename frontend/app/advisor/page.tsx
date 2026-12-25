import type { Metadata } from "next";
import { AdvisorFlags } from "@/components/dashboard/advisor-flags";

export const metadata: Metadata = { title: "Advisor & Review" };

export default function AdvisorPage() {
  return (
    <div className="max-w-3xl">
      <p className="mb-4 text-xs text-muted-foreground">
        For the dates and marketplace above. A flag changes no figure and goes away once its cause is gone.
      </p>
      <AdvisorFlags />
    </div>
  );
}
