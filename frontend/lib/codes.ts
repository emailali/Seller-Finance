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
  "reset",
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
  "other_report",
  "already_processed",
  "no_rows",
  "too_many_statements",
] as const;

export const UPLOAD_NEEDS = [
  "columns",
  "currency",
  "replace",
] as const;

export const CURRENCIES_FOUND = [
  "clear",
  "missing",
  "partly",
  "unclear",
  "mixed",
  "not_possible",
  "no_amounts",
] as const;

export const COLUMN_LOOKS = [
  "empty",
  "amount",
  "number",
  "date",
  "text",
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
  "bank_statement",
  "noon_statement_of_account",
  "noon_fee_documents",
  "noon_stock_report",
  "product_costs",
] as const;

export const LINE_TYPES = [
  "sale",
  "refund",
  "fee",
  "vat",
  "reserve_held",
  "reserve_released",
  "adjustment",
  "unmapped",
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
  "duplicate_reference",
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
  "no_deposit",
  "repeats_statement",
  "note_row",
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
  "noon_account_layouts",
  "noon_partial_refunds",
] as const;

export const FILE_NOTES = [
  "letters_lost",
  "broken_rows",
  "outside_links",
  "files_inside",
  "day_first",
  "month_first",
  "currency_unread",
  "fees_positive",
] as const;

export const SIDE_KINDS = [
  "return",
  "refund",
  "adjustment",
  "reimbursement",
  "reserve",
  "payout",
  "fee_invoice",
  "bank_credit",
  "other",
  "statement_total",
  "balance",
  "stock_count",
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
  "unmapped",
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
  "unmapped",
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
  "unmapped",
  "sale",
  "vat_on_sales",
  "left_out",
] as const;

export const HELD_ROW_ACTIONS = [
  "classify",
  "adjust",
  "skip_only",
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
  "unmapped",
  "payout",
] as const;

export const PAYOUT_ORIGINS = [
  "statement",
  "list",
  "export",
] as const;

export const EXPECTED_FROM = [
  "statement",
  "account_statement",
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

export const ARRIVALS = [
  "arrived",
  "amount_differs",
  "not_due",
  "on_the_way",
  "missing",
  "no_bank_statement",
] as const;

export const CHECK_OUTCOMES = [
  "matches",
  "differs",
  "cannot_check",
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
  "unmapped_lines",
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

// Of ISO 4217, those that the app takes: with two decimals or none.
export const CURRENCIES = "AED AFN ALL AMD AOA ARS AUD AWG AZN BAM BBD BDT BIF BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF CLP CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IRR ISK JMD JPY KES KGS KHR KMF KPW KRW KYD KZT LAK LBP LKR LRD LSL MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TOP TRY TTD TWD TZS UAH UGX USD UYU UZS VED VES VND VUV WST XAF XCD XCG XOF XPF YER ZAR ZMW ZWG".split(" ");

// What a column of each report can hold, and what a sheet must have: one field of each group.
export const REPORT_FIELDS = {
  "amazon_ae_settlement_v2": {
    "fields": [
      "statement_ref",
      "period_start",
      "period_end",
      "paid_on",
      "payout_amount",
      "currency",
      "line_type",
      "order_ref",
      "amount_type",
      "fee_name",
      "amount",
      "posted_on",
      "posted_at",
      "marketplace_sku",
      "quantity",
      "marketplace_name",
      "fee_referral"
    ],
    "needed": [
      [
        "amount"
      ],
      [
        "fee_name",
        "amount_type",
        "line_type"
      ]
    ]
  },
  "amazon_ae_all_orders": {
    "fields": [
      "order_ref",
      "posted_at",
      "order_status",
      "marketplace_sku",
      "other_sku",
      "quantity",
      "currency",
      "amount",
      "vat_amount",
      "shipping_amount",
      "gift_wrap_amount",
      "item_discount",
      "shipping_discount"
    ],
    "needed": [
      [
        "order_ref"
      ],
      [
        "posted_at"
      ],
      [
        "amount"
      ]
    ]
  },
  "noon_statement_detail": {
    "fields": [
      "statement_ref",
      "statement_date",
      "order_ref",
      "item_ref",
      "transaction_ref",
      "marketplace_sku",
      "other_sku",
      "awb_ref",
      "partner_ref",
      "shipped_on",
      "fee_name",
      "order_status",
      "ordered_on",
      "delivered_on",
      "returned_on",
      "currency",
      "sale_amount",
      "fee_referral",
      "fee_fulfilment",
      "price_adjustment",
      "order_subsidy",
      "shipping_credit",
      "other_amount",
      "net_amount"
    ],
    "needed": [
      [
        "net_amount",
        "sale_amount"
      ],
      [
        "fee_name"
      ]
    ]
  },
  "noon_transactions": {
    "fields": [
      "transaction_ref",
      "order_ref",
      "item_ref",
      "ordered_on",
      "posted_on",
      "fee_name",
      "marketplace_sku",
      "line_type",
      "currency",
      "sale_amount",
      "fee_referral",
      "fee_fulfilment",
      "shipping_credit",
      "other_order_fee",
      "order_subsidy",
      "non_order_fee",
      "non_order_subsidy",
      "other_amount",
      "net_amount"
    ],
    "needed": [
      [
        "net_amount",
        "sale_amount"
      ],
      [
        "line_type",
        "transaction_ref",
        "order_ref"
      ]
    ]
  },
  "noon_statement_report": {
    "fields": [
      "statement_ref",
      "statement_date",
      "posted_on",
      "order_ref",
      "item_ref",
      "marketplace_sku",
      "line_type",
      "currency",
      "quantity",
      "sale_amount",
      "fee_referral",
      "fee_fulfilment",
      "fee_shipping",
      "fee_payment",
      "fee_adjustment",
      "fee_vat",
      "net_amount",
      "payout_ref"
    ],
    "needed": [
      [
        "net_amount",
        "sale_amount"
      ],
      [
        "order_ref",
        "statement_ref",
        "line_type"
      ]
    ]
  },
  "noon_payout_summary": {
    "fields": [
      "payout_ref",
      "period_start",
      "period_end",
      "paid_on",
      "currency",
      "sale_amount",
      "refund_amount",
      "fee_referral",
      "fee_fulfilment",
      "fee_vat",
      "reserve_amount",
      "payout_amount",
      "payout_status"
    ],
    "needed": [
      [
        "payout_amount"
      ],
      [
        "payout_ref",
        "paid_on"
      ]
    ]
  },
  "settlement_overview": {
    "fields": [
      "statement_ref",
      "statement_date",
      "period_start",
      "period_end",
      "paid_on",
      "currency",
      "sale_amount",
      "shipping_credit",
      "promotion_amount",
      "refund_amount",
      "fee_total",
      "fee_referral",
      "fee_fulfilment",
      "fee_storage",
      "fee_advertising",
      "reimbursement",
      "reserve_amount",
      "fee_adjustment",
      "net_amount"
    ],
    "needed": [
      [
        "net_amount"
      ],
      [
        "statement_ref",
        "statement_date",
        "period_end",
        "paid_on"
      ]
    ]
  },
  "noon_orders": {
    "fields": [
      "order_ref",
      "marketplace_sku",
      "other_sku",
      "posted_at",
      "item_ref",
      "awb_ref",
      "delivered_on",
      "partner_ref",
      "order_status",
      "quantity",
      "currency",
      "amount",
      "shipping_amount",
      "item_discount"
    ],
    "needed": [
      [
        "order_ref"
      ],
      [
        "posted_at"
      ],
      [
        "amount",
        "item_ref"
      ]
    ]
  },
  "refund_log": {
    "fields": [
      "record_ref",
      "order_ref",
      "marketplace_sku",
      "other_sku",
      "happened_on",
      "record_status",
      "record_kind",
      "reason",
      "amount",
      "quantity",
      "currency"
    ],
    "needed": [
      [
        "happened_on"
      ],
      [
        "amount",
        "record_status"
      ],
      [
        "order_ref",
        "record_ref"
      ]
    ]
  },
  "payout_schedule": {
    "fields": [
      "statement_ref",
      "record_ref",
      "happened_on",
      "record_kind",
      "record_status",
      "reason",
      "amount",
      "currency"
    ],
    "needed": [
      [
        "happened_on"
      ],
      [
        "amount"
      ]
    ]
  },
  "amazon_fba_returns": {
    "fields": [
      "happened_on",
      "order_ref",
      "marketplace_sku",
      "other_sku",
      "quantity",
      "record_kind",
      "reason",
      "record_status",
      "record_ref"
    ],
    "needed": [
      [
        "order_ref"
      ],
      [
        "happened_on"
      ]
    ]
  },
  "amazon_fba_reimbursements": {
    "fields": [
      "happened_on",
      "record_ref",
      "order_ref",
      "reason",
      "marketplace_sku",
      "other_sku",
      "currency",
      "amount",
      "quantity"
    ],
    "needed": [
      [
        "happened_on"
      ],
      [
        "amount"
      ]
    ]
  },
  "uae_fee_tax_invoice": {
    "fields": [
      "record_kind",
      "record_ref",
      "happened_on",
      "period_start",
      "period_end",
      "reason",
      "amount_ex_vat",
      "vat_amount",
      "amount",
      "currency"
    ],
    "needed": [
      [
        "happened_on"
      ],
      [
        "amount"
      ]
    ]
  },
  "bank_statement": {
    "fields": [
      "happened_on",
      "record_ref",
      "credit_amount",
      "debit_amount",
      "amount",
      "currency"
    ],
    "needed": [
      [
        "happened_on"
      ],
      [
        "credit_amount",
        "amount"
      ]
    ]
  },
  "noon_statement_of_account": {
    "fields": [
      "record_ref",
      "happened_on",
      "record_kind",
      "statement_ref",
      "sale_amount",
      "fee_total",
      "amount",
      "fee_name"
    ],
    "needed": [
      [
        "amount"
      ],
      [
        "record_ref",
        "statement_ref",
        "fee_name"
      ]
    ]
  },
  "noon_fee_documents": {
    "fields": [
      "record_ref",
      "record_kind",
      "statement_ref",
      "happened_on",
      "reason",
      "record_status",
      "amount_ex_vat",
      "vat_amount",
      "amount"
    ],
    "needed": [
      [
        "record_ref"
      ],
      [
        "happened_on"
      ],
      [
        "amount"
      ]
    ]
  },
  "noon_stock_report": {
    "fields": [
      "statement_ref",
      "record_ref",
      "reason",
      "marketplace_sku",
      "other_sku",
      "barcode",
      "period_month",
      "quantity",
      "amount",
      "currency",
      "partner_ref",
      "record_kind",
      "units_opening",
      "units_lost",
      "units_closing"
    ],
    "needed": [
      [
        "amount",
        "units_lost"
      ],
      [
        "record_ref",
        "barcode"
      ]
    ]
  },
  "product_costs": {
    "fields": [
      "marketplace_sku",
      "other_sku",
      "barcode",
      "unit_cost",
      "currency"
    ],
    "needed": [
      [
        "marketplace_sku",
        "other_sku"
      ],
      [
        "unit_cost"
      ]
    ]
  }
} as const;
