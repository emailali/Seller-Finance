-- Rolls back 20261227002400_flexible_uploads.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

create or replace function app.guard_held_row_decision() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
declare
  line record;
begin
  if tg_op = 'UPDATE' and (old.voided_at is not null or new.voided_at is null
      or (to_jsonb(new) - 'voided_at' - 'voided_by') <> (to_jsonb(old) - 'voided_at' - 'voided_by')) then
    raise exception 'A decision can only be taken back, once' using errcode = 'check_violation';
  end if;
  if tg_op = 'INSERT' and new.voided_at is not null then
    raise exception 'A new decision cannot be taken back already' using errcode = 'check_violation';
  end if;
  select held.amount, held.reason, held.currency_text, statement.superseded_at, batch.report_type into line
    from app.quarantined_lines held
    join app.statements statement
      on statement.organization_id = held.organization_id and statement.id = held.statement_id
    join app.upload_batches batch
      on batch.organization_id = statement.organization_id and batch.id = statement.upload_batch_id
    where held.organization_id = new.organization_id and held.id = new.quarantined_line_id;
  if not found then
    raise exception 'This held row belongs to no statement' using errcode = 'check_violation';
  end if;
  if line.superseded_at is not null then
    raise exception 'The statement of this held row was replaced' using errcode = 'check_violation';
  end if;
  if tg_op = 'UPDATE' then
    return null;
  end if;
  if line.report_type = 'noon_payout_summary' then
    raise exception 'A list of payouts has no lines to classify' using errcode = 'check_violation';
  end if;
  if new.kind = 'classification' then
    if line.amount is null or line.reason = 'unsupported_currency' then
      raise exception 'Without an amount that was read in AED, a row needs a manual adjustment'
        using errcode = 'check_violation';
    end if;
    if new.amount <> line.amount then
      raise exception 'A classification keeps the amount that was read' using errcode = 'check_violation';
    end if;
  elsif new.carried_from is null and line.amount is not null then
    raise exception 'The amount of this row was read, so it cannot be typed' using errcode = 'check_violation';
  end if;
  if new.carried_from is null and (new.classification = 'left_out') and line.reason not in (
    'duplicate_payout', 'period_already_imported', 'other_marketplace', 'duplicate_row'
  ) then
    raise exception 'Only a double row, or one of another marketplace, can be left out'
      using errcode = 'check_violation';
  end if;
  if line.reason = 'other_marketplace' and new.classification <> 'left_out' then
    raise exception 'A row of another marketplace cannot count for this account' using errcode = 'check_violation';
  end if;
  return null;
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
          'record_ref', 'record_kind', 'record_status', 'reason', 'happened_on'
        )
    )
$$;

alter table app.column_mappings drop column positions;
alter table app.upload_batches drop column member_choices;

alter table app.side_records drop constraint side_records_kind_check;
alter table app.side_records add constraint side_records_kind_check check (kind in (
  'return', 'refund', 'adjustment', 'reimbursement', 'reserve', 'payout', 'fee_invoice'
));
alter table app.order_lines drop constraint order_lines_order_status_check;
alter table app.order_lines add constraint order_lines_order_status_check
  check (order_status in ('shipped', 'returning', 'returned'));
comment on column app.order_lines.marketplace_sku is null;
alter table app.order_lines alter column marketplace_sku set not null;

alter table app.held_row_decisions drop constraint held_row_decisions_classification_check;
alter table app.held_row_decisions add constraint held_row_decisions_classification_check check (classification in (
    'sale', 'vat_on_sales', 'commission', 'fulfilment', 'storage', 'advertising', 'other_fees', 'vat_on_fees',
    'vat_withheld', 'refunds', 'rebates', 'penalties', 'adjustments', 'shipping_credits', 'reimbursements',
    'reserve_held', 'reserve_released', 'left_out'
));
alter table app.statement_lines drop constraint statement_lines_line_type_check;
alter table app.statement_lines add constraint statement_lines_line_type_check check (line_type in (
  'sale', 'refund', 'fee', 'vat', 'reserve_held', 'reserve_released', 'adjustment'
));
