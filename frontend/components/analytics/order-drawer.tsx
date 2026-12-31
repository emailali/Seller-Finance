"use client";

import { PencilLine, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useCallback } from "react";
import { Currency, Money, useCurrency } from "@/components/shared/money";
import { StatusBadge } from "@/components/shared/status-badge";
import { Tag } from "@/components/shared/tag";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { useAsync } from "@/hooks/use-async";
import { BALANCE, CLASSIFICATION_LABEL, isZero } from "@/lib/analytics";
import { api } from "@/lib/api";
import { MATCH, MATCH_REASON, stageBadge, STAGE_REASON, STEP_LABEL } from "@/lib/orders";
import { formatDate, formatPeriod } from "@/lib/period";
import { MARKETPLACE_LABEL, type OrderDetail, type OrderItem, type OrderItemDetail } from "@/lib/types";
import { SIDE_LABEL, SIDE_STATE_LABEL } from "@/lib/uploads";
import { OrderMarks } from "./order-marks";

interface OrderDrawerProps {
  item: OrderItem | null;
  onClose: () => void;
}

export function OrderDrawer({ item, onClose }: OrderDrawerProps) {
  return (
    <Sheet open={item !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full gap-0 overflow-y-auto bg-card sm:max-w-lg">
        {item && (
          <>
            <div className="border-b px-5 pt-5 pr-12 pb-4">
              <SheetTitle className="num text-base break-all">{item.order_ref}</SheetTitle>
              <SheetDescription className="text-xs">{MARKETPLACE_LABEL[item.marketplace]}, {item.account}</SheetDescription>
            </div>
            <Content accountId={item.account_id} orderRef={item.order_ref} />
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

function Content({ accountId, orderRef }: { accountId: string; orderRef: string }) {
  const currency = useCurrency()!; // the list that this row is from always has one
  const { data, error, retry } = useAsync(useCallback(
    () => api.getOrder(accountId, orderRef, currency), [accountId, orderRef, currency],
  ));
  if (error)
    return (
      <div role="alert" className="p-5 text-sm">
        <p>This order could not be loaded. {error}</p>
        <Button variant="outline" size="sm" className="mt-3" onClick={retry}>Try again</Button>
      </div>
    );
  if (!data)
    return (
      <div aria-busy="true" className="space-y-3 p-5">
        <span className="sr-only">Loading the order</span>
        <div aria-hidden className="h-40 animate-pulse rounded-lg bg-subtle motion-reduce:animate-none" />
      </div>
    );
  return (
    <div className="divide-y">
      {data.items.map((item) => <Product key={`${item.sku} ${item.other_sku}`} item={item} />)}
      <Statements rows={data.statements} />
      <Records rows={data.records} />
      <HeldRows rows={data.held_rows} />
      <p className="px-5 py-4 text-xs text-muted-foreground">
        All of this comes from reports that you saved. Nothing is read from {MARKETPLACE_LABEL[data.marketplace]} or a bank directly.
      </p>
    </div>
  );
}

const Heading = ({ children }: { children: React.ReactNode }) => (
  <h3 className="mb-2 text-xs font-medium text-muted-foreground">{children}</h3>
);
const Line = ({ label, children }: { label: React.ReactNode; children: React.ReactNode }) => (
  <div className="flex items-baseline justify-between gap-4 py-1">
    <dt>{label}</dt>
    <dd className="text-right">{children}</dd>
  </div>
);
const orNone = (value: string | null) =>
  value === null ? <span className="text-xs text-muted-foreground">Not stated</span> : <Money value={value} currency={false} />;

function Product({ item }: { item: OrderItemDetail }) {
  const { charged } = item;
  return (
    <section aria-label={item.sku ?? "Product not named"} className="px-5 py-4 text-sm">
      <h3 className="num font-medium break-all">{item.sku ?? "Product not named"}</h3>
      <p className="text-xs text-muted-foreground">
        {[
          item.quantity !== null && `${item.quantity} ${item.quantity === 1 ? "unit" : "units"}`,
          item.sold_on && `sold ${formatDate(item.sold_on)}`,
          item.other_sku && item.other_sku !== item.sku && `marketplace number ${item.other_sku}`,
        ].filter(Boolean).join(", ")}
      </p>
      <div className="mt-2 flex flex-wrap gap-1.5">
        <StatusBadge {...stageBadge(item)} />
        <StatusBadge {...MATCH[item.match]} />
      </div>
      <OrderMarks item={item} />
      {(item.stage_reason || item.match_reasons.length > 0) && (
        <ul className="mt-2 space-y-0.5 text-xs text-muted-foreground">
          {item.stage_reason && <li>{STAGE_REASON[item.stage_reason]}.</li>}
          {item.match_reasons.map((reason) => <li key={reason}>{MATCH_REASON[reason]}.</li>)}
        </ul>
      )}

      {charged && (
        <div className="mt-4">
          <Heading>What the buyer was charged (<Currency />), from the {charged.source === "statement" ? "statement" : "orders report"}</Heading>
          <dl className="divide-y">
            <Line label="Products"><Money value={charged.products} currency={false} /></Line>
            <Line label="Shipping and gift wrap">{orNone(charged.shipping)}</Line>
            <Line label="VAT shown apart from the price">{orNone(charged.vat)}</Line>
            <Line label="Discounts that you gave">{orNone(charged.seller_discounts)}</Line>
            {!isZero(charged.marketplace_paid) && (
              <Line label="Paid by the marketplace, not the buyer"><Money value={charged.marketplace_paid} currency={false} /></Line>
            )}
            <Line label={<span className="font-medium">Paid by the buyer</span>}>
              <span className="font-medium">{orNone(charged.buyer_paid)}</span>
            </Line>
          </dl>
        </div>
      )}

      <div className="mt-4">
        <Heading>What the statements paid (<Currency />)</Heading>
        {item.steps.length === 0 ? <p className="text-xs text-muted-foreground">No saved statement has this product yet.</p> : (
          <dl className="divide-y">
            {item.steps.map(({ step, amount, manual_amount: manual }) => (
              <Line
                key={step}
                label={(
                  <>
                    {STEP_LABEL[step]}
                    {!isZero(manual) && (
                      <span className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                        <Tag icon={PencilLine}>By hand</Tag> <Money value={manual} currency={false} />
                      </span>
                    )}
                  </>
                )}
              >
                <Money value={amount} currency={false} />
              </Line>
            ))}
            <Line label={<span className="font-medium">Net on statements</span>}>
              <Money value={item.net_total} currency={false} className="font-semibold" />
            </Line>
          </dl>
        )}
        {!isZero(item.refund_requested) && (
          <p className="mt-2 text-xs text-muted-foreground">
            A refund of <Money value={item.refund_requested} className="text-foreground" /> was asked for. It is not in this sum.
          </p>
        )}
        {item.held_rows > 0 && (
          <p className="mt-2 text-xs text-muted-foreground">
            Held rows with <Money value={item.held_amount} className="text-foreground" /> are not in this sum.
          </p>
        )}
      </div>
    </section>
  );
}

function Statements({ rows }: { rows: OrderDetail["statements"] }) {
  if (rows.length === 0) return null;
  return (
    <section aria-label="Statements" className="px-5 py-4 text-sm">
      <Heading>Statements that pay for it</Heading>
      <ul className="divide-y">
        {rows.map((row) => (
          <li key={row.id} className="flex items-start justify-between gap-4 py-2 first:pt-0 last:pb-0">
            <div className="min-w-0">
              <p className="num break-all">{row.statement_ref}</p>
              <p className="text-xs text-muted-foreground">
                {row.period_start ? formatPeriod({ from: row.period_start, to: row.ended_on }) : `Ended ${formatDate(row.ended_on)}`}
              </p>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                <StatusBadge status={BALANCE[row.balance].status} label={row.balance === "passed" ? "Matches its total" : BALANCE[row.balance].label} />
                <StatusBadge
                  status={row.is_bank_confirmed ? BALANCE[row.bank].status : "incomplete"}
                  label={row.is_bank_confirmed ? `Bank: ${BALANCE[row.bank].label.toLowerCase()}` : "Bank not confirmed"}
                />
                {row.is_rebuilt && <Tag icon={RefreshCw}>Rebuilt</Tag>}
              </div>
            </div>
            <Money value={row.amount} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function Records({ rows }: { rows: OrderDetail["records"] }) {
  if (rows.length === 0) return null;
  return (
    <section aria-label="From your lists" className="px-5 py-4 text-sm">
      <Heading>From your lists, in no sum above</Heading>
      <ul className="divide-y">
        {rows.map((row, index) => (
          <li key={index} className="flex items-start justify-between gap-4 py-2 first:pt-0 last:pb-0">
            <div className="min-w-0">
              <p>{SIDE_LABEL[row.kind]}: {row.status_text ?? SIDE_STATE_LABEL[row.state]}</p>
              <p className="text-xs wrap-anywhere text-muted-foreground">
                {[formatDate(row.happened_on), row.record_ref, row.sku, row.label].filter(Boolean).join(", ")}
              </p>
            </div>
            {row.amount !== null && <Money value={row.amount} />}
          </li>
        ))}
      </ul>
    </section>
  );
}

function HeldRows({ rows }: { rows: OrderDetail["held_rows"] }) {
  if (rows.length === 0) return null;
  return (
    <section aria-label="Held rows" className="px-5 py-4 text-sm">
      <Heading>Rows that were held for review</Heading>
      <ul className="divide-y">
        {rows.map((row, index) => (
          <li key={index} className="py-2 first:pt-0 last:pb-0">
            <div className="flex items-start justify-between gap-4">
              <p className="min-w-0 wrap-anywhere">{row.label ?? "No label"}</p>
              {row.amount === null ? <span className="text-xs text-muted-foreground">Unreadable</span> : <Money value={row.amount} />}
            </div>
            <p className="text-xs text-muted-foreground">{row.detail}</p>
            {row.decision ? (
              <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs">
                <Tag icon={PencilLine}>{row.is_adjustment ? "Typed in" : "Decided"}: {CLASSIFICATION_LABEL[row.decision]}</Tag>
                {row.decided_amount !== null && <Money value={row.decided_amount} />}
              </p>
            ) : (
              <Link
                href={`/uploads?result=${encodeURIComponent(row.upload_id)}`}
                className="mt-1 inline-flex min-h-6 items-center text-xs font-medium text-primary-ink underline-offset-4 hover:underline"
              >
                See it in its upload
              </Link>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
