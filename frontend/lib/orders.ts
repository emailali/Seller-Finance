import { DEDUCTION_LABEL } from "./analytics";
import type { DataStatus, OrderItem, OrderMatch, OrderStage, OrderStep } from "./types";

/** What `/analytics?orders=…` can ask for. */
export const ORDER_LINKS: Record<string, { stage?: OrderStage; match?: OrderMatch }> = {
  all: {}, unmatched: { match: "unmatched" }, unverified: { stage: "unverified" },
};

export const STAGE_LABEL: Record<OrderStage, string> = {
  settled: "Settled", refunded: "Refunded", refund_pending: "Refund pending", awaiting_payout: "Awaiting payout",
  unverified: "Unverified", unknown: "Not known to this page",
};
const STAGE_STATUS: Record<OrderStage, DataStatus> = {
  settled: "complete", refunded: "complete", refund_pending: "estimated", awaiting_payout: "incomplete",
  unverified: "incomplete", unknown: "incomplete",
};
/** An order that should have been on a statement by now is more than incomplete. */
export const stageBadge = ({ stage, stage_reason: reason }: Pick<OrderItem, "stage" | "stage_reason">) => ({
  status: reason === "missing_from_statements" ? ("discrepancy" as const) : STAGE_STATUS[stage],
  label: STAGE_LABEL[stage],
});

export const STAGE_REASON: Record<NonNullable<OrderItem["stage_reason"]>, string> = {
  refund_requested: "A refund was requested, and no statement shows it yet",
  item_returned: "The item came back, and no statement shows a refund yet",
  refund_status_unknown: "A list names a refund, and its status is not clear",
  refund_not_on_a_statement: "A list says it was refunded, and no statement shows it yet",
  no_statement_saved: "No statement of this account is saved yet",
  missing_from_statements: "Later statements are saved, and none of them has this order",
  only_held_rows: "Only rows that wait for review name this order",
  only_on_a_list: "Only a list names this order, such as a refund log",
};

export const MATCH: Record<OrderMatch, { status: DataStatus; label: string }> = {
  exact: { status: "matched", label: "Exact match" },
  probable: { status: "estimated", label: "Probable match" },
  unmatched: { status: "incomplete", label: "Unmatched" },
  unknown: { status: "incomplete", label: "Match not known" },
};
export const MATCH_REASON: Record<OrderItem["match_reasons"][number], string> = {
  order_number_written_differently: "The order number is written in two ways",
  product_code_written_differently: "The product code is written in two ways",
  other_product_code: "Joined by the marketplace's own product number",
  product_not_named: "The statement does not name the product",
  dates_far_apart: "The sale and the statement are far apart in time",
  no_orders_export: "Needs orders export: no saved orders report has this order",
  product_not_in_order: "The orders report has this order without this product",
  not_on_a_statement: "On no saved statement",
};

export const STEP_LABEL: Record<OrderStep, string> = {
  ...DEDUCTION_LABEL, sale: "Sale", vat_on_sales: "VAT on sales", marketplace_paid: "Paid by the marketplace",
};

export const itemsText = (count: number) => `${count.toLocaleString("en-US")} ${count === 1 ? "item" : "items"}`;
export const itemKey = (item: OrderItem) => [item.account_id, item.order_ref, item.sku, item.other_sku].join("|");
