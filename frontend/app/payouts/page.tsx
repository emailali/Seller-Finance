import { Scale } from "lucide-react";
import type { Metadata } from "next";
import { ComingNext } from "@/components/shared/coming-next";

export const metadata: Metadata = { title: "Payouts & Reconciliation" };

export default function Page() {
  return (
    <ComingNext
      icon={Scale}
      heading="Payouts are not connected yet"
      summary="Payouts will come from your uploaded statements."
      items={[
        "Each payout, its statement and its bank confirmation",
        "Differences between the statement and the deposit",
        "Reserves held and released",
      ]}
    />
  );
}
