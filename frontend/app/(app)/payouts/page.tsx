import type { Metadata } from "next";
import { MonthCheck } from "@/components/payouts/month-check";
import { Payouts } from "@/components/payouts/payouts";

export const metadata: Metadata = { title: "Payouts & Reconciliation" };

export default function Page() {
  return (
    <div className="space-y-4">
      <Payouts />
      <MonthCheck />
    </div>
  );
}
