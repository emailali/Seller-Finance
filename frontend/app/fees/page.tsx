import type { Metadata } from "next";
import { Fees } from "@/components/fees/fees";

export const metadata: Metadata = { title: "Fees & Refunds" };

export default function Page() {
  return <Fees />;
}
