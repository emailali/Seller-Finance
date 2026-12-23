import { Receipt } from "lucide-react";
import type { Metadata } from "next";
import { ComingNext } from "@/components/shared/coming-next";

export const metadata: Metadata = { title: "Fees & Refunds" };

export default function Page() {
  return (
    <ComingNext
      icon={Receipt}
      heading="Fees are not connected yet"
      summary="Fees and refunds will come from your uploaded statements."
      items={[
        "Commission, fulfilment and advertising by month",
        "Refunds and the fees returned with them",
        "Charges that do not match the published rate",
      ]}
    />
  );
}
