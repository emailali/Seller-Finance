import { formatCount, rowsText } from "./analytics";
import { formatAmount } from "./money";
import type { AdvisorFlag, BridgeKey, CurrencyCode, FigureReason, FlagTarget, OverviewResponse } from "./types";

const some = (count: number, one: string, many = `${one}s`) => `${formatCount(count)} ${count === 1 ? one : many}`;
const verb = (count: number, one: string, many: string) => (count === 1 ? one : many);

export const BRIDGE_LABEL: Record<BridgeKey, string> = {
  contribution: "Contribution after marketplace costs", vat_collected: "VAT collected on sales",
  vat_on_fees: "VAT charged on marketplace fees", before_reserves: "Together, whatever the VAT is",
  reserve_held: "Reserve held by marketplace", reserve_released: "Earlier reserve released",
  adjustments: "Reimbursements, penalties and other adjustments", unmapped: "Lines whose type is not known yet",
  payout: "Expected payout",
  unknown: "A step that this page does not know",
};

/** Why a figure is not confirmed. The most serious reason comes first from the server. */
export function reasonText(reason: FigureReason, data: Pick<OverviewResponse, "held_rows" | "lines_without_vat_facts">) {
  const texts: Record<FigureReason, string> = {
    discrepancy: "A statement does not match its stated total",
    held_rows: `${rowsText(data.held_rows)} held for review, not in this figure`,
    vat_unknown: `VAT not known for ${some(data.lines_without_vat_facts, "line")}, so this is a range`,
    vat_estimated: "Some VAT is worked out at 5%",
    cannot_check: "Cannot be checked: a statement has no total to compare with",
    no_statement: "No statement ended in this range",
  };
  return texts[reason];
}

const TARGET: Record<FlagTarget, { label: string; href: string }> = {
  analytics: { label: "Open Analytics", href: "/analytics" },
  orders: { label: "See orders", href: "/analytics?orders=all" },
  unmatched_orders: { label: "See unmatched", href: "/analytics?orders=unmatched" },
  unverified_orders: { label: "See unverified", href: "/analytics?orders=unverified" },
  uploads: { label: "Open Uploads", href: "/uploads" },
  payouts: { label: "Open Payouts", href: "/payouts" },
  products: { label: "Enter costs", href: "/products" },
};

export interface FlagText {
  badge: string;
  title: string;
  detail: string;
  action: { label: string; href: string } | null;
}

/** The server sends codes and numbers only, so every link here is one of this app. */
export function flagText(flag: AdvisorFlag, currency: CurrencyCode | null): FlagText {
  const { kind, check, count, other_count: other, amount, names } = flag;
  const money = amount === null ? "" : `${currency ? `${currency} ` : ""}${formatAmount(amount)}`;
  const listed = names.length === 0 ? "" : ` ${names.join(", ")}${count > names.length ? " and others" : ""}.`;
  // Its count is of rows, so it cannot tell whether statements are left out. The server names up to three.
  const inStatements = names.length === 0 ? "" : ` In ${names.join(", ")}${names.length === 3 ? ", for example" : ""}.`;
  const action = flag.target && TARGET[flag.target];
  switch (kind) {
    case "statement_mismatch":
      return {
        badge: "Does not match", action,
        title: `${some(count, "statement")} ${verb(count, "does", "do")} not match`,
        detail: `${amount === null ? "" : `Off by ${money} in total. `}No figure is changed to close the gap.${listed}`,
      };
    case "bank_mismatch":
      return {
        badge: "Bank differs", action,
        title: `${some(count, "deposit")} ${verb(count, "differs", "differ")} from the payout`,
        detail: `Off by ${money} in total, by what a member entered.${listed}`,
      };
    case "quarantined_lines":
      return {
        badge: "Held for review", action,
        title: `${rowsText(count)} ${verb(count, "waits", "wait")} for your review`,
        detail: `${money} is held and in none of the figures.${other > 0 ? ` ${rowsText(other)} without a readable amount.` : ""}${inStatements}`,
      };
    case "unmapped_lines":
      return {
        badge: "Not mapped", action,
        title: `${some(count, "line")} ${verb(count, "has", "have")} a label that the app does not know`,
        detail: `They change the payout by ${money}, and count as no sale, fee or refund.${inStatements}`,
      };
    case "decision_conflicts":
      return {
        badge: "Your decision", action,
        title: `${some(count, "decision")} of yours ${verb(count, "differs", "differ")} from the report`,
        detail: "The app now reads the row differently. Your decision counts until you change it.",
      };
    case "cannot_check":
      return {
        badge: "Cannot be checked", action,
        title: `${some(count, "statement")} cannot be checked`,
        detail: `The report states no total to compare with, so nothing confirms the payout.${listed}`,
      };
    case "vat_unknown":
      return {
        badge: "VAT not known", action,
        title: `VAT is not known for ${some(count, "line")}`,
        detail: "Net sales, costs and contribution are shown as a range. No rate is guessed.",
      };
    case "needs_orders_export":
      return {
        badge: "Needs orders export", action,
        title: `${some(count, "item")} ${verb(count, "needs", "need")} an orders export`,
        detail: "Your statements name them, but no saved orders report does. Upload the orders report for these dates.",
      };
    case "unverified_orders":
      return {
        badge: "Unverified", action,
        title: `${some(count, "item")} ${verb(count, "is", "are")} unverified`,
        detail: "No saved statement settles them, and they are too old or too unclear to count as awaiting payout.",
      };
    case "buyer_paid_unknown":
      return {
        badge: "Not stated", action,
        title: `What the buyer paid is blank for ${some(count, "Noon item")}`,
        detail: "Noon's reports state your proceeds, not the buyer's payment. It is left empty and never estimated.",
      };
    case "missing_cogs":
      return {
        badge: "Missing COGS", action,
        title: count > 0
          ? `${some(count, "product")} ${verb(count, "has", "have")} no product cost`
          : `${some(other, "sold item")} ${verb(other, "names", "name")} no product`,
        detail: `No contribution after product costs is shown without them.${
          count > 0 && other > 0 ? ` ${some(other, "more item")} ${verb(other, "names", "name")} no product.` : ""}${listed}`,
      };
    case "decided_by_hand":
      return {
        badge: "By hand", action,
        title: `${rowsText(count)} ${verb(count, "counts", "count")} as a member decided`,
        detail: `Together they change the payout by ${money}.${other > 0 ? ` ${some(other, "amount")} ${verb(other, "was", "were")} typed in, and no check counts ${verb(other, "it", "them")}.` : ""}`,
      };
    case "unconfirmed_payout":
      return {
        badge: "Unconfirmed", action,
        title: `${some(count, "payout")} not confirmed at your bank`,
        detail: `${money} is expected. Compare it with your bank statement, and enter what arrived.`,
      };
    case "header_check":
      return {
        badge: "Check headers", action,
        title: check === "noon_orders_layout"
          ? "Noon orders: headers not confirmed"
          : check === "amazon_side_layouts" ? "Amazon returns and reimbursements: headers not confirmed" : "A report's headers are not confirmed",
        detail: "The app expects likely column names. Compare them with a live export before you rely on this report.",
      };
    case "live_checks":
      return {
        badge: "To confirm", action,
        title: `${some(count, "fact")} to confirm on a live export`,
        detail: "Such as how dates are written and whether fees include VAT. Each upload lists its own. They block nothing.",
      };
    default:
      return { badge: "To review", action, title: "Something needs a look", detail: "This page does not know this flag yet. Reload it to get the newest version." };
  }
}
