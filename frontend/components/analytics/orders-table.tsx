"use client";

import { ChevronLeft, ChevronRight, Search, X } from "lucide-react";
import { useId, useState } from "react";
import { Card } from "@/components/shared/card";
import { Currency, Money } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { formatCount, isZero } from "@/lib/analytics";
import { itemKey, itemsText, MATCH, MATCH_REASON, stageBadge, STAGE_LABEL, STAGE_REASON } from "@/lib/orders";
import { formatDate } from "@/lib/period";
import { MARKETPLACE_LABEL, type OrderItem } from "@/lib/types";
import { cn } from "@/lib/utils";
import { OrderDrawer } from "./order-drawer";
import { OrderMarks } from "./order-marks";
import type { OrderFilters, Orders } from "./use-orders";

// The order, its money and its stage always show. What the other columns held moves under those as the card narrows.
const FROM_SMALL = "@max-xl:hidden";
const FROM_MEDIUM = "@max-4xl:hidden";
const UNDER_SMALL = "@xl:hidden";
const UNDER_MEDIUM = "@4xl:hidden";

interface OrdersTableProps {
  orders: Orders;
  ref?: React.Ref<HTMLElement>;
}

export function OrdersTable({ orders, ref }: OrdersTableProps) {
  const id = useId();
  const { data, error, loading, filters, setFilters, setOffset } = orders;
  const [open, setOpen] = useState<OrderItem | null>(null);
  const head = "px-3 py-2 font-medium @max-xl:px-2 whitespace-nowrap";
  const last = data ? data.offset + data.items.length : 0;
  const without = (key: keyof OrderFilters) => setFilters({ ...filters, [key]: undefined });
  const chips = [
    filters.stage && { key: "stage" as const, text: STAGE_LABEL[filters.stage] },
    filters.match && { key: "match" as const, text: MATCH[filters.match].label },
    filters.statement && { key: "statement" as const, text: `Statement ${filters.statement.name}` },
    filters.search && { key: "search" as const, text: `"${filters.search}"` },
  ].filter((chip) => !!chip);
  return (
    <section ref={ref} tabIndex={-1} aria-labelledby={`${id}-title`} className="scroll-mt-24 rounded-xl outline-none">
      <Card className="@container min-w-0 p-0">
        <div className="flex flex-wrap items-end justify-between gap-3 px-5 pt-5 pb-3 @max-xl:px-4">
          <div>
            <h2 id={`${id}-title`} className="font-semibold">Orders and Products</h2>
            <p className="text-xs text-muted-foreground"><Currency />. One row for each product of an order. Open one to see every step.</p>
          </div>
          <form
            role="search" className="flex w-full gap-2 sm:w-72"
            onSubmit={(event) => {
              event.preventDefault();
              const text = String(new FormData(event.currentTarget).get("search")).trim();
              setFilters({ ...filters, search: text || undefined });
            }}
          >
            <Input
              // A cleared filter also clears the field.
              key={filters.search ?? ""} name="search" defaultValue={filters.search} maxLength={100}
              aria-label="Order number or product code" placeholder="Order number or product code" className="h-8 text-sm"
            />
            <Button type="submit" variant="outline" size="icon-sm" aria-label="Search orders"><Search /></Button>
          </form>
        </div>
        {chips.length > 0 && (
          <ul aria-label="Filters in use" className="flex flex-wrap gap-1.5 px-5 pb-3 @max-xl:px-4">
            {chips.map(({ key, text }) => (
              <li key={key} className="max-w-full">
                <Button variant="outline" size="sm" className="h-7 max-w-full" aria-label={`Remove filter ${text}`} onClick={() => without(key)}>
                  <span className="truncate">{text}</span> <X aria-hidden />
                </Button>
              </li>
            ))}
          </ul>
        )}
        <p role="status" className="sr-only">{data && !loading && `${itemsText(data.total)} shown`}</p>
        {error ? (
          <div role="alert" className="border-t px-5 py-6 text-sm">
            <p>The orders could not be loaded. {error}</p>
            <Button variant="outline" size="sm" className="mt-3" onClick={orders.retry}>Try again</Button>
          </div>
        ) : !data ? (
          <div className="h-40 animate-pulse border-t motion-reduce:animate-none"><span className="sr-only">Loading orders</span></div>
        ) : data.items.length === 0 ? (
          <p className="border-t px-5 py-10 text-center text-sm text-muted-foreground">
            {chips.length > 0 ? "No order fits these filters." : "No saved report names an order in this range."}
          </p>
        ) : (
          <div
            aria-busy={loading} tabIndex={0} role="region" aria-label="Table of orders"
            className={cn("max-h-[32rem] overflow-auto border-t transition-opacity", loading && "opacity-60")}
          >
            <table className="w-full text-sm @max-[19rem]:[&_:is(td,thead_th)]:px-1 @max-[19rem]:[&_th_span]:whitespace-normal">
              <thead className="sticky top-0 z-10 bg-subtle text-xs">
                <tr>
                  <th scope="col" className={cn(head, "pl-5 text-left @max-xl:pl-4")}>Order and product</th>
                  <th scope="col" className={cn(head, "text-left", FROM_MEDIUM)}>Sold</th>
                  <th scope="col" className={cn(head, "text-left", FROM_SMALL)}>Stage</th>
                  <th scope="col" className={cn(head, "text-left", FROM_MEDIUM)}>Match</th>
                  <th scope="col" className={cn(head, "text-right", FROM_MEDIUM)}>Order value</th>
                  <th scope="col" className={cn(head, "text-right")}>On statements</th>
                  <th scope="col" className="w-9"><span className="sr-only">Every step</span></th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {data.items.map((item) => <Row key={itemKey(item)} item={item} onOpen={() => setOpen(item)} />)}
              </tbody>
            </table>
          </div>
        )}
        {data && data.total > data.items.length && (
          <div className="flex items-center justify-between gap-3 border-t px-5 py-2 text-xs text-muted-foreground @max-xl:px-4">
            <span className="num">{formatCount(data.offset + 1)} to {formatCount(last)} of {formatCount(data.total)}</span>
            <span className="flex gap-1">
              <Button
                variant="ghost" size="icon-sm" aria-label="Newer orders" disabled={data.offset === 0 || loading}
                onClick={() => setOffset(Math.max(0, data.offset - PAGE))}
              >
                <ChevronLeft />
              </Button>
              <Button
                variant="ghost" size="icon-sm" aria-label="Older orders" disabled={last >= data.total || loading}
                onClick={() => setOffset(data.offset + PAGE)}
              >
                <ChevronRight />
              </Button>
            </span>
          </div>
        )}
      </Card>
      <OrderDrawer item={open} onClose={() => setOpen(null)} />
    </section>
  );
}

/** The same as the page of the server. */
const PAGE = 50;

function Row({ item, onOpen }: { item: OrderItem; onOpen: () => void }) {
  const cell = "px-3 py-2.5 @max-xl:px-2";
  const under = "mt-0.5 block text-xs font-normal whitespace-nowrap text-muted-foreground";
  const name = item.sku ? `${item.order_ref}, ${item.sku}` : item.order_ref;
  const match = <StatusBadge {...MATCH[item.match]} />;
  const why = item.stage_reason && <span className="mt-1 block max-w-56 text-xs text-muted-foreground">{STAGE_REASON[item.stage_reason]}</span>;
  const value = item.order_price === null
    ? <span className="text-xs whitespace-nowrap text-muted-foreground">Not known</span>
    : <Money value={item.order_price} currency={false} />;
  return (
    <tr className="align-top hover:bg-subtle">
      <th scope="row" className={cn(cell, "pl-5 text-left font-normal @max-xl:pl-4")}>
        <span className="num block font-medium break-all">{item.order_ref}</span>
        <span className="num block text-xs break-all text-muted-foreground">{item.sku ?? "Product not named"}</span>
        <span className={cn("block text-xs text-muted-foreground", FROM_SMALL)}>{MARKETPLACE_LABEL[item.marketplace]}, {item.account}</span>
        {item.sold_on && <span className={cn("num", under, UNDER_MEDIUM)}>Sold {formatDate(item.sold_on)}</span>}
        <span className={cn("mt-1.5 block", UNDER_SMALL)}><StatusBadge {...stageBadge(item)} />{why}</span>
        <span className={cn("mt-1.5 block", UNDER_MEDIUM)}>{match}</span>
        <OrderMarks item={item} />
      </th>
      <td className={cn(cell, "num whitespace-nowrap", FROM_MEDIUM)}>
        {item.sold_on ? formatDate(item.sold_on) : <span className="font-sans text-xs text-muted-foreground">Not known</span>}
      </td>
      <td className={cn(cell, FROM_SMALL)}><StatusBadge {...stageBadge(item)} />{why}</td>
      <td className={cn(cell, FROM_MEDIUM)}>
        {match}
        {item.match_reasons.map((reason) => (
          <span key={reason} className="mt-1 block max-w-56 text-xs text-muted-foreground">{MATCH_REASON[reason]}</span>
        ))}
      </td>
      <td className={cn(cell, "text-right", FROM_MEDIUM)}>{value}</td>
      <td className={cn(cell, "text-right font-medium")}>
        {item.statements.length > 0
          ? <Money value={item.net_total} currency={false} />
          : <span className="text-xs font-normal whitespace-nowrap text-muted-foreground">None yet</span>}
        {item.net_in_range !== item.net_total && (
          <span className={under}>In range <Money value={item.net_in_range} currency={false} /></span>
        )}
        {!isZero(item.refund_total) && <span className={under}>Refund <Money value={item.refund_total} currency={false} /></span>}
        {item.order_price !== null && (
          <span className={cn(under, UNDER_MEDIUM)}>Value <Money value={item.order_price} currency={false} /></span>
        )}
      </td>
      <td className="py-1.5 pr-3 text-right @max-xl:pr-1">
        <Button variant="ghost" size="icon-sm" aria-label={`Every step of ${name}`} title="Every step" onClick={onOpen}>
          <ChevronRight />
        </Button>
      </td>
    </tr>
  );
}
