// Written by backend/app/codes.py from the types of the API. Do not edit it by hand.

export const DATA_STATUSES = [
  "discrepancy",
  "incomplete",
  "estimated",
  "matched",
  "complete",
] as const;

export const SELLER_MARKETPLACES = [
  "amazon_ae",
  "noon",
] as const;

export const UPLOAD_FILE_TYPES = [
  "csv",
  "xlsx",
] as const;

export const UPLOAD_STATES = [
  "uploaded",
  "inspected",
  "identified",
  "mapped",
  "validated",
  "previewed",
  "confirmed",
  "processing",
  "processed",
  "failed",
  "cancelled",
  "expired",
] as const;

export const FILE_PROBLEMS = [
  "has_password",
  "has_macros",
  "unsafe_path",
  "expands_too_much",
  "too_many_parts",
  "too_many_sheets",
  "too_many_rows",
  "too_many_columns",
  "cell_too_long",
  "too_complex",
  "too_slow",
  "not_text",
  "no_table",
  "broken_file",
] as const;

export const REPORT_PROBLEMS = [
  "unknown_report",
  "already_processed",
  "no_rows",
  "too_many_statements",
] as const;

export const REPORT_TYPES = [
  "amazon_ae_settlement_v2",
  "amazon_ae_all_orders",
  "noon_statement_detail",
  "noon_transactions",
  "noon_statement_report",
  "noon_payout_summary",
  "settlement_overview",
  "noon_orders",
  "amazon_fba_returns",
  "amazon_fba_reimbursements",
  "refund_log",
  "payout_schedule",
  "uae_fee_tax_invoice",
] as const;

export const LINE_TYPES = [
  "sale",
  "refund",
  "fee",
  "vat",
  "reserve_held",
  "reserve_released",
  "adjustment",
] as const;

export const HELD_REASONS = [
  "unknown_line_type",
  "unreadable_amount",
  "unreadable_date",
  "unreadable_reference",
  "missing_sku",
  "unsupported_currency",
  "amounts_do_not_add_up",
  "conflicting_signs",
  "conflicting_columns",
  "conflicting_statement_facts",
  "duplicate_payout",
  "period_already_imported",
  "other_marketplace",
  "duplicate_row",
  "member_decision",
  "broken_row",
] as const;

export const IGNORED_REASONS = [
  "statement_header",
  "cancelled",
  "not_shipped",
  "already_imported",
  "total_row",
  "repeated_header",
] as const;

export const BALANCES = [
  "passed",
  "failed",
  "not_possible",
] as const;

export const LIVE_CHECKS = [
  "noon_fee_sign",
  "noon_partner_sku_header",
  "amazon_item_price_vat",
  "date_format",
  "amazon_labels",
  "noon_sales_vat",
  "amazon_fee_vat",
  "noon_orders_layout",
  "amazon_side_layouts",
] as const;

export const FILE_NOTES = [
  "letters_lost",
  "broken_rows",
  "outside_links",
  "files_inside",
] as const;

export const SIDE_KINDS = [
  "return",
  "refund",
  "adjustment",
  "reimbursement",
  "reserve",
  "payout",
  "fee_invoice",
] as const;

export const SIDE_STATES = [
  "pending",
  "done",
  "rejected",
  "unknown",
] as const;

export const DEDUCTIONS = [
  "commission",
  "fulfilment",
  "storage",
  "advertising",
  "other_fees",
  "vat_on_fees",
  "vat_withheld",
  "refunds",
  "rebates",
  "penalties",
  "adjustments",
  "shipping_credits",
  "reimbursements",
  "reserve_held",
  "reserve_released",
] as const;

export const HEALTH_STATES = [
  "empty",
  "discrepancy",
  "held_rows",
  "cannot_check",
  "matched",
] as const;

export const NOT_COUNTED = [
  "same_money",
  "payout_list",
  "orders",
  "side_list",
  "no_statement",
] as const;

export const INVOICE_STATES = [
  "no_invoice",
  "matches",
  "within_range",
  "differs",
] as const;

export const ORDER_STAGES = [
  "settled",
  "refunded",
  "refund_pending",
  "awaiting_payout",
  "unverified",
] as const;

export const STAGE_REASONS = [
  "refund_requested",
  "item_returned",
  "refund_status_unknown",
  "refund_not_on_a_statement",
  "no_statement_saved",
  "missing_from_statements",
  "only_held_rows",
  "only_on_a_list",
] as const;

export const ORDER_MATCHES = [
  "exact",
  "probable",
  "unmatched",
] as const;

export const MATCH_REASONS = [
  "order_number_written_differently",
  "product_code_written_differently",
  "other_product_code",
  "product_not_named",
  "dates_far_apart",
  "no_orders_export",
  "product_not_in_order",
  "not_on_a_statement",
] as const;

export const ORDER_STEPS = [
  "sale",
  "vat_on_sales",
  "marketplace_paid",
  "commission",
  "fulfilment",
  "storage",
  "advertising",
  "other_fees",
  "vat_on_fees",
  "vat_withheld",
  "refunds",
  "rebates",
  "penalties",
  "adjustments",
  "shipping_credits",
  "reimbursements",
  "reserve_held",
  "reserve_released",
] as const;

export const CLASSIFICATIONS = [
  "commission",
  "fulfilment",
  "storage",
  "advertising",
  "other_fees",
  "vat_on_fees",
  "vat_withheld",
  "refunds",
  "rebates",
  "penalties",
  "adjustments",
  "shipping_credits",
  "reimbursements",
  "reserve_held",
  "reserve_released",
  "sale",
  "vat_on_sales",
  "left_out",
] as const;

export const HELD_ROW_ACTIONS = [
  "classify",
  "adjust",
  "upload_again",
] as const;

export const DECISION_FATES = [
  "kept",
  "no_longer_needed",
  "conflict",
  "cannot_be_kept",
] as const;

export const FIGURE_REASONS = [
  "discrepancy",
  "held_rows",
  "vat_unknown",
  "vat_estimated",
  "cannot_check",
  "no_statement",
] as const;

export const BRIDGE_STEPS = [
  "contribution",
  "vat_collected",
  "vat_on_fees",
  "before_reserves",
  "reserve_held",
  "reserve_released",
  "adjustments",
  "payout",
] as const;

export const PAYOUT_ORIGINS = [
  "statement",
  "list",
  "export",
] as const;

export const EXPECTED_FROM = [
  "statement",
  "list",
  "worked_out",
  "export",
] as const;

export const PAYOUT_STATES = [
  "confirmed",
  "differs",
  "waiting",
  "no_deposit_due",
] as const;

export const COST_STATES = [
  "known",
  "partly",
  "no_cost",
  "no_quantity",
  "counted_earlier",
  "not_sold",
] as const;

export const FLAG_KINDS = [
  "statement_mismatch",
  "bank_mismatch",
  "quarantined_lines",
  "decision_conflicts",
  "cannot_check",
  "vat_unknown",
  "needs_orders_export",
  "unverified_orders",
  "buyer_paid_unknown",
  "missing_cogs",
  "decided_by_hand",
  "unconfirmed_payout",
  "header_check",
  "live_checks",
] as const;

export const FLAG_TARGETS = [
  "analytics",
  "orders",
  "unmatched_orders",
  "unverified_orders",
  "uploads",
  "payouts",
  "products",
] as const;

export const LEAD_REGIONS = [
  "Dubai",
  "Abu Dhabi",
  "Sharjah",
  "Ajman",
  "Ras Al Khaimah",
  "Fujairah",
  "Umm Al Quwain",
  "Saudi Arabia",
  "Elsewhere in the GCC",
  "Elsewhere",
] as const;

export const ISSUE_KINDS = [
  "wrong_figure",
  "upload",
  "not_working",
  "unclear",
  "other",
] as const;

export const LEAD_MARKETPLACES = [
  "Amazon.ae",
  "Noon",
  "Amazon.ae and Noon",
  "Not selling yet",
] as const;
