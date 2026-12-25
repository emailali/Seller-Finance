import type { Metadata } from "next";
import { Products } from "@/components/products/products";

export const metadata: Metadata = { title: "Products / SKUs" };

export default function Page() {
  return <Products />;
}
