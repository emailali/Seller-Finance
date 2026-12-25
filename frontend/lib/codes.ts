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
  "has_external_links",
  "has_embedded_files",
  "unsafe_path",
  "expands_too_much",
  "too_many_parts",
  "too_many_sheets",
  "too_many_rows",
  "too_many_columns",
  "cell_too_long",
  "too_complex",
  "too_slow",
  "unknown_encoding",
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
  "no_statement",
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
