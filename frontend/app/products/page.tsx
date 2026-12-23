import { Package } from "lucide-react";
import type { Metadata } from "next";
import { ComingNext } from "@/components/shared/coming-next";

export const metadata: Metadata = { title: "Products / SKUs" };

export default function Page() {
  return (
    <ComingNext
      icon={Package}
      heading="Products are not connected yet"
      summary="Products will come from the order lines in your statements."
      items={[
        "Every SKU, with Amazon.ae and Noon listings joined",
        "Product cost entry, needed for profit after COGS",
        "Contribution by SKU",
      ]}
    />
  );
}
