-- Rolls back 20261230002500_many_reports.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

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
          'record_ref', 'record_kind', 'record_status', 'reason', 'happened_on', 'credit_amount', 'debit_amount'
        )
    )
$$;

revoke update (seller_refs) on app.upload_batches from app_backend;
alter table app.upload_batches drop column seller_refs;

alter table app.quarantined_lines drop constraint quarantined_lines_reason_check;
alter table app.quarantined_lines add constraint quarantined_lines_reason_check check (reason in (
  'unknown_line_type', 'unreadable_amount', 'unreadable_date', 'unsupported_currency', 'vat_mismatch',
  'unreadable_reference', 'amounts_do_not_add_up', 'missing_sku', 'conflicting_signs', 'conflicting_columns',
  'conflicting_statement_facts', 'duplicate_payout', 'period_already_imported', 'other_marketplace', 'duplicate_row',
  'member_decision', 'broken_row'
));

alter table app.side_records drop column units;
alter table app.side_records drop constraint side_records_has_a_day;
alter table app.side_records alter column happened_on set not null;
alter table app.side_records drop constraint side_records_kind_check;
alter table app.side_records add constraint side_records_kind_check check (kind in (
  'return', 'refund', 'adjustment', 'reimbursement', 'reserve', 'payout', 'fee_invoice', 'bank_credit', 'other'
));

drop index app.statement_lines_record_idx;
alter table app.statement_lines drop column item_ref, drop column awb_ref, drop column record_ref,
  drop column other_sku, drop column shipped_on, drop column delivered_on;
comment on column app.order_lines.amount_inc_vat is null;
alter table app.order_lines drop column item_ref, drop column awb_ref, drop column delivered_on;
alter table app.order_lines alter column amount_inc_vat set not null;
