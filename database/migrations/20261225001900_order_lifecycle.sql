-- What the order-level and cash-lifecycle view needs: the product of a statement line, more about an order, and lists
-- that say where money is without being a statement (returns, refunds, reserves, payout schedules, fee tax invoices).

alter table app.statement_lines add column marketplace_sku text
  check (char_length(marketplace_sku) between 1 and 100 and marketplace_sku !~ '@');
comment on column app.statement_lines.marketplace_sku is
  'As the statement prints it. Empty for lines that name no product, and for all lines saved before migration 19.';
-- Order numbers are compared without hyphens and capitals (see backend/app/lifecycle.py).
create index statement_lines_order_idx on app.statement_lines (
  organization_id, (lower(translate(order_ref::text, '-_', '')))
) where order_ref is not null;
create index order_lines_order_idx on app.order_lines (
  organization_id, (lower(translate(order_ref::text, '-_', '')))
) where superseded_at is null;

alter table app.order_lines add column order_status text not null default 'shipped'
  check (order_status in ('shipped', 'returning', 'returned'));
alter table app.order_lines add column other_sku text
  check (char_length(other_sku) between 1 and 100 and other_sku !~ '@');
alter table app.order_lines add column shipping_amount app.statement_amount check (shipping_amount >= 0);
alter table app.order_lines add column discount_amount app.statement_amount check (discount_amount >= 0);
comment on column app.order_lines.other_sku is 'The marketplace''s own product number: an ASIN or a Noon SKU.';
comment on column app.order_lines.shipping_amount is
  'What the buyer was charged for shipping and gift wrap, as printed. Empty if the report does not say.';
comment on column app.order_lines.discount_amount is
  'What the seller''s promotions took off, as a positive number. Empty if the report does not say.';

alter table app.upload_files add column refused_code text check (refused_code ~ '^[a-z0-9_]{1,64}$');
comment on column app.upload_files.refused_code is
  'Why this file was set aside while the other files of the upload went on. Nothing of it was read.';
grant update (refused_code) on app.upload_files to app_backend;

create table app.side_records (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  marketplace_account_id uuid not null,
  upload_file_id uuid not null,
  sheet_number smallint not null default 1 check (sheet_number >= 1),
  row_number integer not null check (row_number >= 1),
  kind text not null check (kind in (
    'return', 'refund', 'adjustment', 'reimbursement', 'reserve', 'payout', 'fee_invoice'
  )),
  state text not null check (state in ('pending', 'done', 'rejected', 'unknown')),
  status_text text check (char_length(status_text) between 1 and 120 and status_text !~ '@'),
  record_ref app.marketplace_ref,
  statement_ref app.marketplace_ref,
  order_ref app.marketplace_ref,
  marketplace_sku text check (char_length(marketplace_sku) between 1 and 100 and marketplace_sku !~ '@'),
  other_sku text check (char_length(other_sku) between 1 and 100 and other_sku !~ '@'),
  label text check (char_length(label) between 1 and 120 and label !~ '@'),
  quantity integer check (quantity > 0),
  happened_on date not null,
  period_start date,
  period_end date,
  amount app.statement_amount, -- empty if the list states none, such as a list of returned items
  vat_amount app.statement_amount,
  currency char(3) check (currency = 'AED'),
  created_at timestamptz not null default now(),
  superseded_at timestamptz,
  unique (organization_id, id),
  unique (organization_id, upload_file_id, sheet_number, row_number),
  foreign key (organization_id, marketplace_account_id)
    references app.marketplace_accounts (organization_id, id) on delete restrict,
  foreign key (organization_id, upload_file_id)
    references app.upload_files (organization_id, id) on delete restrict,
  constraint side_records_amount_has_currency check (num_nonnulls(amount, vat_amount) = 0 or currency is not null),
  constraint side_records_vat_is_of_an_invoice check (vat_amount is null or kind = 'fee_invoice'),
  constraint side_records_period check (num_nonnulls(period_start, period_end) in (0, 2) and period_start <= period_end)
);
comment on table app.side_records is
  'Lists next to the statements. They never count towards a net payout, because the statements hold that money.';
create index side_records_account_idx on app.side_records (organization_id, marketplace_account_id, kind, happened_on);
create index side_records_order_idx on app.side_records (
  organization_id, (lower(translate(order_ref::text, '-_', '')))
) where superseded_at is null;

alter table app.side_records enable row level security;
alter table app.side_records force row level security;
create policy tenant_isolation on app.side_records for all to app_backend
  using (
    organization_id = (
      select member.organization_id
      from app.organization_members as member
      where member.organization_id = nullif(current_setting('app.organization_id', true), '')::uuid
        and member.user_id = nullif(current_setting('app.user_id', true), '')::uuid
        and member.removed_at is null
    )
  )
  with check (
    organization_id = (
      select member.organization_id
      from app.organization_members as member
      where member.organization_id = nullif(current_setting('app.organization_id', true), '')::uuid
        and member.user_id = nullif(current_setting('app.user_id', true), '')::uuid
        and member.removed_at is null
    )
  );
create policy viewer_cannot_insert on app.side_records as restrictive for insert to app_backend
  with check ((select app.member_role()) in ('owner', 'accountant'));
create policy viewer_cannot_update on app.side_records as restrictive for update to app_backend
  using (true)
  with check ((select app.member_role()) in ('owner', 'accountant'));

revoke all on app.side_records from public;
do $$
declare
  api_role text;
begin
  for api_role in
    select rolname from pg_roles where rolname in ('anon', 'authenticated', 'service_role', 'authenticator')
  loop
    execute format('revoke all on app.side_records from %I', api_role);
  end loop;
end
$$;
grant select, insert on app.side_records to app_backend;
grant update (superseded_at) on app.side_records to app_backend;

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

alter table app.quarantined_lines drop constraint quarantined_lines_reason_check;
alter table app.quarantined_lines add constraint quarantined_lines_reason_check check (reason in (
  'unknown_line_type', 'unreadable_amount', 'unreadable_date', 'unsupported_currency', 'vat_mismatch',
  'unreadable_reference', 'amounts_do_not_add_up', 'missing_sku', 'conflicting_signs', 'conflicting_columns',
  'conflicting_statement_facts', 'duplicate_payout', 'period_already_imported', 'other_marketplace', 'duplicate_row',
  'member_decision', 'broken_row'
));
