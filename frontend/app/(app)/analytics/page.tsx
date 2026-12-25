import type { Metadata } from "next";
import { Analytics } from "@/components/analytics/analytics";
import { ORDER_LINKS } from "@/lib/orders";

export const metadata: Metadata = { title: "Analytics" };

/** `?orders=unmatched` opens the list of orders with that filter, which is how the Overview's flags link to it. */
export default async function Page({ searchParams }: {
  searchParams: Promise<{ orders?: string | string[] }>;
}) {
  const { orders } = await searchParams;
  const link = typeof orders === "string" && Object.hasOwn(ORDER_LINKS, orders) ? orders : undefined;
  return <Analytics key={link} openOrders={link ? ORDER_LINKS[link] : undefined} />;
}
