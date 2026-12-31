import {
  ARRIVALS, BALANCES, CHECK_OUTCOMES, COST_STATES, DATA_STATUSES, DEDUCTIONS, EXPECTED_FROM, PAYOUT_ORIGINS, PAYOUT_STATES, SELLER_MARKETPLACES,
  SIDE_STATES,
} from "./codes.ts";
import {
  amount, checkFigure, count, currency, day, fail, flag, known, list, object, oneOf, orNull, text, type Json,
} from "./contract.ts";
import type { FeesPage, Payout, PayoutPage, ProductCost, ProductPage, Reconciliation } from "./types.ts";

/** The checks of the Payouts, Fees and Products pages. See contract.ts for what they are for. */
function percent(value: unknown, field: string) {
  if (typeof value !== "string" || !/^-?\d+\.\d$/.test(value)) fail(field);
}

function checkRange(body: Json) {
  const period = object(body.period, "period");
  for (const key of ["from", "to"]) day(period[key], `period.${key}`);
  oneOf(body.marketplace, ["all", ...SELLER_MARKETPLACES], "marketplace");
  orNull(body.latest_statement_on, day, "latest_statement_on");
}

export function checkPayout(value: unknown): Payout {
  const row = object(value, "payouts");
  for (const key of ["account_id", "account", "payout_ref", "upload_id"]) text(row[key], `payouts.${key}`);
  oneOf(row.marketplace, SELLER_MARKETPLACES, "payouts.marketplace");
  known(row, "origin", PAYOUT_ORIGINS, "unknown", "payouts.origin");
  known(row, "expected_from", EXPECTED_FROM, "unknown", "payouts.expected_from");
  known(row, "state", PAYOUT_STATES, "unknown", "payouts.state");
  known(row, "report_check", BALANCES, "not_possible", "payouts.report_check");
  for (const key of ["period_start", "paid_on"]) orNull(row[key], day, `payouts.${key}`);
  day(row.ended_on, "payouts.ended_on");
  for (const key of ["net_payout", "stated", "listed", "report_difference"]) orNull(row[key], amount, `payouts.${key}`);
  for (const key of ["expected", "held_amount", "reserve_held", "reserve_released"]) amount(row[key], `payouts.${key}`);
  count(row.held_rows, "payouts.held_rows", 0);
  if (row.confirmation !== null) {
    const said = object(row.confirmation, "confirmation");
    for (const key of ["bank_amount", "difference"]) amount(said[key], `confirmation.${key}`);
    day(said.received_on, "confirmation.received_on");
    text(said.confirmed_at, "confirmation.confirmed_at");
  }
  for (const part of list(row.taken_back, "taken_back")) {
    const said = object(part, "taken_back");
    amount(said.bank_amount, "taken_back.bank_amount");
    day(said.received_on, "taken_back.received_on");
    for (const key of ["confirmed_at", "taken_back_at"]) text(said[key], `taken_back.${key}`);
  }
  return value as Payout;
}

export function checkPayouts(value: unknown): PayoutPage {
  const body = object(value, "payouts");
  currency(body.currency);
  checkRange(body);
  const totals = object(body.totals, "totals");
  for (const key of ["payouts", "confirmed", "waiting", "listed_only"]) count(totals[key], `totals.${key}`, 0);
  for (const key of ["received", "difference"]) orNull(totals[key], amount, `totals.${key}`);
  for (const key of ["expected", "waiting_amount", "listed_only_amount", "reserve_held", "reserve_released"])
    amount(totals[key], `totals.${key}`);
  list(body.payouts, "payouts").forEach(checkPayout);
  for (const part of list(body.planned, "planned")) {
    const row = object(part, "planned");
    text(row.account, "planned.account");
    oneOf(row.marketplace, SELLER_MARKETPLACES, "planned.marketplace");
    oneOf(row.kind, ["reserve", "payout"], "planned.kind");
    known(row, "state", SIDE_STATES, "unknown", "planned.state");
    for (const key of ["status_text", "record_ref"]) orNull(row[key], text, `planned.${key}`);
    day(row.happened_on, "planned.happened_on");
    orNull(row.amount, amount, "planned.amount");
  }
  count(body.planned_total, "planned_total", 0);
  return value as PayoutPage;
}

export function checkReconciliation(value: unknown): Reconciliation {
  const body = object(value, "reconciliation");
  currency(body.currency);
  const period = object(body.period, "period");
  for (const key of ["from", "to"]) day(period[key], `period.${key}`);
  oneOf(body.marketplace, ["all", ...SELLER_MARKETPLACES], "marketplace");
  oneOf(body.state, ["empty", "differs", "incomplete", "matches"], "state");
  for (const key of ["problems", "arrived", "not_due"]) count(body[key], key, 0);
  for (const key of ["arrived_amount", "not_due_amount"]) amount(body[key], key);
  orNull(body.bank_until, day, "bank_until");
  for (const part of list(body.statements, "statements")) {
    const row = object(part, "statements");
    for (const key of ["account_id", "account", "statement_ref"]) text(row[key], `statements.${key}`);
    day(row.ended_on, "statements.ended_on");
    flag(row.is_saved, "statements.is_saved");
    count(row.held_rows, "statements.held_rows", 0);
    for (const key of ["read", "stated", "difference", "charged", "invoiced", "invoice_difference"]) orNull(row[key], amount, `statements.${key}`);
    // An outcome that this page does not know must never read as a pass
    for (const key of ["payout", "invoices"]) known(row, key, CHECK_OUTCOMES, "cannot_check", `statements.${key}`);
  }
  for (const part of list(body.payouts, "payouts")) {
    const row = object(part, "payouts");
    for (const key of ["account_id", "account"]) text(row[key], `payouts.${key}`);
    for (const key of ["statement_ref", "bank_ref"]) orNull(row[key], text, `payouts.${key}`);
    amount(row.amount, "payouts.amount");
    day(row.day, "payouts.day");
    for (const key of ["is_sent", "by_amount"]) flag(row[key], `payouts.${key}`);
    known(row, "state", ARRIVALS, "unknown", "payouts.state");
    orNull(row.received, amount, "payouts.received");
    orNull(row.received_on, day, "payouts.received_on");
  }
  for (const part of list(body.balances, "balances")) {
    const row = object(part, "balances");
    for (const key of ["account_id", "account"]) text(row[key], `balances.${key}`);
    for (const key of ["opening", "closing", "calculated", "difference"]) orNull(row[key], amount, `balances.${key}`);
    known(row, "outcome", CHECK_OUTCOMES, "cannot_check", "balances.outcome");
  }
  if (body.orders !== null) {
    const orders = object(body.orders, "orders");
    for (const key of ["delivered", "on_statements", "not_yet", "missing"]) count(orders[key], `orders.${key}`, 0);
    known(orders, "outcome", CHECK_OUTCOMES, "cannot_check", "orders.outcome");
    for (const part of list(orders.items, "orders.items")) {
      const item = object(part, "orders.items");
      for (const key of ["account", "order_ref"]) text(item[key], `orders.items.${key}`);
      orNull(item.item_ref, text, "orders.items.item_ref");
      day(item.delivered_on, "orders.items.delivered_on");
    }
  }
  if (body.stock !== null) {
    const stock = object(body.stock, "stock");
    for (const key of ["payments", "on_statements"]) count(stock[key], `stock.${key}`, 0);
    for (const key of ["units_lost", "units_found"]) if (stock[key] !== null) count(stock[key], `stock.${key}`, 0);
    for (const key of ["amount", "amount_on_statements", "difference"]) amount(stock[key], `stock.${key}`);
    known(stock, "outcome", CHECK_OUTCOMES, "cannot_check", "stock.outcome");
  }
  return value as Reconciliation;
}

export function checkFees(value: unknown): FeesPage {
  const body = object(value, "fees");
  currency(body.currency);
  checkRange(body);
  known(body, "status", DATA_STATUSES, "incomplete");
  for (const key of ["statements", "held_rows", "refunded_products_total", "unusual_total", "compared_items"])
    count(body[key], key, 0);
  for (const key of ["gross_sales", "fees", "charged", "given_back", "vat_on_fees", "refunds", "unusual_above"])
    amount(body[key], key);
  for (const key of ["fees_percent", "refunds_percent"]) orNull(body[key], percent, key);
  for (const part of list(body.groups, "groups")) {
    const group = object(part, "groups");
    known(group, "key", DEDUCTIONS, "unknown", "groups.key");
    amount(group.amount, "groups.amount");
    orNull(group.percent_of_sales, percent, "groups.percent_of_sales");
  }
  for (const part of list(body.names, "names")) {
    const row = object(part, "names");
    known(row, "group", DEDUCTIONS, "unknown", "names.group");
    oneOf(row.marketplace, SELLER_MARKETPLACES, "names.marketplace");
    orNull(row.name, text, "names.name");
    flag(row.is_by_hand, "names.is_by_hand");
    count(row.lines, "names.lines");
    for (const key of ["charged", "given_back", "amount"]) amount(row[key], `names.${key}`);
  }
  for (const part of list(body.points, "points")) {
    const point = object(part, "points");
    for (const key of ["from", "to"]) day(point[key], `points.${key}`);
    for (const one of Object.values(object(point.groups, "points.groups"))) amount(one, "points.groups");
    amount(point.refunds, "points.refunds");
    orNull(point.percent_of_sales, percent, "points.percent_of_sales");
  }
  flag(body.points_are_months, "points_are_months");
  for (const part of list(body.refunded_products, "refunded_products")) {
    const row = object(part, "refunded_products");
    if (row.marketplace !== null) oneOf(row.marketplace, SELLER_MARKETPLACES, "refunded_products.marketplace");
    for (const key of ["account", "sku"]) orNull(row[key], text, `refunded_products.${key}`);
    count(row.items, "refunded_products.items", 0);
    for (const key of ["sold", "refunded", "fees_given_back"]) amount(row[key], `refunded_products.${key}`);
    orNull(row.percent_of_sales, percent, "refunded_products.percent_of_sales");
  }
  for (const part of list(body.unusual, "unusual")) {
    const row = object(part, "unusual");
    for (const key of ["account_id", "account", "order_ref", "sku"]) text(row[key], `unusual.${key}`);
    oneOf(row.marketplace, SELLER_MARKETPLACES, "unusual.marketplace");
    for (const key of ["sold", "charged", "difference"]) amount(row[key], `unusual.${key}`);
    for (const key of ["percent", "usual_percent"]) orNull(row[key], percent, `unusual.${key}`);
    count(row.compared_items, "unusual.compared_items");
  }
  return value as FeesPage;
}

export function checkCost(value: unknown): ProductCost {
  const cost = object(value, "costs");
  text(cost.id, "costs.id");
  amount(cost.unit_cost, "costs.unit_cost");
  day(cost.effective_from, "costs.effective_from");
  return value as ProductCost;
}

function checkCode(value: unknown) {
  const code = object(value, "listings");
  for (const key of ["account_id", "account", "sku"]) text(code[key], `listings.${key}`);
  oneOf(code.marketplace, SELLER_MARKETPLACES, "listings.marketplace");
}

export function checkProducts(value: unknown): ProductPage {
  const body = object(value, "products");
  currency(body.currency);
  checkRange(body);
  const totals = object(body.totals, "totals");
  for (const key of [
    "products_sold", "items_without_product", "items_without_cost", "items_without_quantity", "items_counted_earlier", "products_without_cost",
  ]) count(totals[key], `totals.${key}`, 0);
  for (const key of ["contribution", "not_by_product"]) checkFigure(totals[key], `totals.${key}`);
  amount(totals.product_costs, "totals.product_costs");
  if (totals.contribution_after_product_costs !== null)
    checkFigure(totals.contribution_after_product_costs, "totals.contribution_after_product_costs");
  for (const part of list(body.products, "products")) {
    const row = object(part, "products");
    orNull(row.id, text, "products.id");
    const codes = list(row.listings, "listings");
    if (codes.length === 0) fail("listings");
    codes.forEach(checkCode);
    for (const key of ["sold_items", "items_without_quantity", "items_without_cost", "items_counted_earlier"]) count(row[key], `products.${key}`, 0);
    if (row.units !== null) count(row.units, "products.units", 0);
    for (const key of ["net_sales", "contribution"]) checkFigure(row[key], `products.${key}`);
    amount(row.product_costs, "products.product_costs");
    if (row.contribution_after_product_costs !== null) {
      checkFigure(row.contribution_after_product_costs, "products.contribution_after_product_costs");
      // A figure after costs that are not all known would look like a result
      if (row.items_without_cost !== 0 || row.items_without_quantity !== 0) fail("products.contribution_after_product_costs");
    }
    known(row, "cost_state", COST_STATES, "unknown", "products.cost_state");
    list(row.costs, "costs").forEach(checkCost);
    if (row.same_code_as !== null) checkCode(row.same_code_as);
  }
  for (const key of ["statements", "products_total"]) count(body[key], key, 0);
  flag(body.can_change, "can_change");
  return value as ProductPage;
}
