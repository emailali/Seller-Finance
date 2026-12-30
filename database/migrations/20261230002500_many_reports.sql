-- One upload with many reports of one account and month (30 December).
--
-- 1. Orders exports without amounts: a delivered item can be looked for on the statements.
-- 2. What links a line to the other reports: item, shipment and reference number, and the marketplace's own SKU.
-- 3. Three more lists: totals and balances of a statement of account, and counted stock.
-- 4. The seller number that a report prints, so that the file of one client is not added to another by mistake.

alter table app.order_lines alter column amount_inc_vat drop not null;
alter table app.order_lines add column item_ref app.marketplace_ref;
alter table app.order_lines add column awb_ref app.marketplace_ref;
alter table app.order_lines add column delivered_on date;
comment on column app.order_lines.amount_inc_vat is 'Empty if the orders export prints no amounts.';

alter table app.statement_lines add column item_ref app.marketplace_ref;
alter table app.statement_lines add column awb_ref app.marketplace_ref;
alter table app.statement_lines add column record_ref app.marketplace_ref;
alter table app.statement_lines add column other_sku text
  check (char_length(other_sku) between 1 and 100 and other_sku !~ '@');
alter table app.statement_lines add column shipped_on date;
alter table app.statement_lines add column delivered_on date;
comment on column app.statement_lines.record_ref is 'The reference number of the row. It tells whether a row is saved twice.';
comment on column app.statement_lines.awb_ref is 'The shipment. Some fees are for a shipment and name no product.';
create index statement_lines_record_idx on app.statement_lines (organization_id, record_ref)
  where record_ref is not null;

alter table app.side_records drop constraint side_records_kind_check;
alter table app.side_records add constraint side_records_kind_check check (kind in (
  'return', 'refund', 'adjustment', 'reimbursement', 'reserve', 'payout', 'fee_invoice', 'bank_credit', 'other',
  'statement_total', 'balance', 'stock_count'
));
alter table app.side_records alter column happened_on drop not null;
alter table app.side_records add constraint side_records_has_a_day
  check (happened_on is not null or kind = 'stock_count');
alter table app.side_records add column units integer;
alter table app.side_records add constraint side_records_units_are_of_stock
  check (units is null or kind = 'stock_count');
comment on column app.side_records.units is 'Units that a stock report shows as lost (below zero) or found.';

-- duplicate_reference: the same reference number, item and amount again. It waits for a member and never counts twice.
alter table app.quarantined_lines drop constraint quarantined_lines_reason_check;
alter table app.quarantined_lines add constraint quarantined_lines_reason_check check (reason in (
  'unknown_line_type', 'unreadable_amount', 'unreadable_date', 'unsupported_currency', 'vat_mismatch',
  'unreadable_reference', 'amounts_do_not_add_up', 'missing_sku', 'conflicting_signs', 'conflicting_columns',
  'conflicting_statement_facts', 'duplicate_payout', 'period_already_imported', 'other_marketplace', 'duplicate_row',
  'member_decision', 'broken_row',
  'duplicate_reference'
));

alter table app.upload_batches add column seller_refs text[] not null default '{}'
  check (cardinality(seller_refs) <= 20 and array_position(seller_refs, null) is null
    and array_to_string(seller_refs, '') ~ '^[A-Za-z0-9._-]*$');
comment on column app.upload_batches.seller_refs is 'The numbers that the marketplace gives the seller, as printed in the files.';
grant update (seller_refs) on app.upload_batches to app_backend;

create or replace function app.mapping_is_allowed(mapping jsonb) returns boolean
  language sql immutable
  set search_path = pg_catalog
as $$
  select jsonb_typeof(mapping) = 'object'
    and mapping <> '{}'::jsonb
    and not exists (
      select from jsonb_each(case when jsonb_typeof(mapping) = 'object' then mapping else '{}'::jsonb end) as pair
      where jsonb_typeof(pair.value) <> 'string'
        or pair.value #>> '{}' not in (
          'statement_ref', 'payout_ref', 'order_ref', 'marketplace_sku', 'quantity', 'line_type', 'fee_name',
          'posted_at', 'posted_on', 'period_start', 'period_end', 'currency',
          'amount_ex_vat', 'vat_amount', 'amount_inc_vat', 'vat_rate',
          'opening_balance', 'closing_balance', 'stated_total', 'payout_amount', 'paid_on',
          'amount', 'amount_type', 'order_status',
          'statement_date', 'ordered_on', 'delivered_on', 'returned_on', 'item_ref', 'transaction_ref',
          'sale_amount', 'refund_amount', 'fee_referral', 'fee_fulfilment', 'fee_shipping', 'fee_payment',
          'fee_adjustment', 'fee_vat', 'shipping_credit', 'other_order_fee', 'order_subsidy', 'non_order_fee',
          'non_order_subsidy', 'price_adjustment', 'other_amount', 'reserve_amount', 'net_amount', 'payout_status',
          'marketplace_name', 'fee_total', 'fee_storage', 'fee_advertising', 'promotion_amount', 'reimbursement',
          'other_sku', 'shipping_amount', 'shipping_vat', 'gift_wrap_amount', 'item_discount', 'shipping_discount',
          'record_ref', 'record_kind', 'record_status', 'reason', 'happened_on', 'credit_amount', 'debit_amount',
          'awb_ref', 'shipped_on', 'partner_ref', 'unit_cost', 'barcode', 'period_month',
          'units_opening', 'units_lost', 'units_closing'
        )
    )
$$;
