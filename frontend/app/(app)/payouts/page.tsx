import type { Metadata } from "next";
import { Payouts } from "@/components/payouts/payouts";

export const metadata: Metadata = { title: "Payouts & Reconciliation" };

export default function Page() {
  return <Payouts />;
}
