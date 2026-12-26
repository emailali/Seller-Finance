"use client";

import { useSearchParams } from "next/navigation";
import { ORDER_LINKS } from "@/lib/orders";
import { Analytics } from "./analytics";

/** `?orders=unmatched` opens the list of orders with that filter, which is how the Overview's flags link to it. */
export function AnalyticsPage() {
  const orders = useSearchParams().get("orders");
  const link = orders !== null && Object.hasOwn(ORDER_LINKS, orders) ? orders : undefined;
  return <Analytics key={link} openOrders={link ? ORDER_LINKS[link] : undefined} />;
}
