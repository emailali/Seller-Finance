-- Rolls back 20261231002600_currencies.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

create or replace function app.guard_upload_batch() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
declare
  steps constant text[] := array[
    'uploaded', 'inspected', 'identified', 'mapped', 'validated', 'previewed',
    'confirmed', 'processing', 'processed'
  ];
  from_step int;
  to_step int;
begin
  if tg_op = 'INSERT' then
    if new.state <> 'uploaded' then
      raise exception 'A batch starts as uploaded, not %', new.state using errcode = 'check_violation';
    end if;
    return new;
  end if;

  if old.state in ('processed', 'failed', 'cancelled', 'expired') then
    raise exception 'Batch is final: %', old.state using errcode = 'check_violation';
  end if;

  from_step := array_position(steps, old.state);
  to_step := array_position(steps, new.state);
  if new.state <> old.state and not (
    coalesce(to_step = from_step + 1, false) -- an end state has no step number
    or new.state = 'failed'
    or (new.state in ('cancelled', 'expired') and from_step < array_position(steps, 'confirmed'))
  ) then
    raise exception 'Batch cannot move from % to %', old.state, new.state using errcode = 'check_violation';
  end if;

  if old.preview_fingerprint is not null and new.preview_fingerprint is distinct from old.preview_fingerprint then
    raise exception 'The preview fingerprint cannot change' using errcode = 'check_violation';
  end if;
  if old.confirmed_at is not null and (
    new.confirmed_at, new.confirmed_by, new.confirm_idempotency_key, new.confirm_request_hash
  ) is distinct from (
    old.confirmed_at, old.confirmed_by, old.confirm_idempotency_key, old.confirm_request_hash
  ) then
    raise exception 'The confirmation cannot change' using errcode = 'check_violation';
  end if;
  if new.confirmed_at is not null and old.confirmed_at is null and new.state <> 'confirmed' then
    raise exception 'A confirmation belongs to the confirmed step' using errcode = 'check_violation';
  end if;
  if from_step >= array_position(steps, 'identified')
     and new.marketplace_account_id is distinct from old.marketplace_account_id then
    raise exception 'The marketplace account cannot change after identification' using errcode = 'check_violation';
  end if;

  new.updated_at := now();
  return new;
end
$$;

drop index app.payout_confirmations_one_live_idx;
create unique index payout_confirmations_one_live_idx
  on app.payout_confirmations (organization_id, marketplace_account_id, payout_ref) where voided_at is null;
drop index app.product_costs_one_live_idx;
create unique index product_costs_one_live_idx
  on app.product_costs (organization_id, product_id, effective_from) where voided_at is null;

alter table app.order_lines alter column currency set not null;
revoke update (currency) on app.expenses from app_backend;
alter table app.expenses alter column currency set default 'AED';
alter table app.payout_confirmations alter column currency set default 'AED';
alter table app.product_costs alter column currency set default 'AED';
do $$
declare
  one record;
begin
  for one in
    select con.conrelid::regclass as of_table, con.conname
    from pg_constraint con
    where con.contype = 'c' and con.connamespace = 'app'::regnamespace
      and con.conrelid <> 'app.upload_batches'::regclass
      and pg_get_constraintdef(con.oid) ~ '\(\(?currency ~ ''\^\[A-Z\]'
  loop
    execute format('alter table %s drop constraint %I', one.of_table, one.conname);
    execute format('alter table %s add constraint %I check (currency = ''AED'')', one.of_table, one.conname);
  end loop;
end
$$;

comment on column app.upload_batches.member_currency is
  'What the member said, for a report that has no currency column. Empty if the report states its currency.';
alter table app.upload_batches drop constraint upload_batches_member_currency_check;
alter table app.upload_batches add constraint upload_batches_member_currency_check check (member_currency = 'AED');
alter table app.upload_batches
  drop column currency, drop column currency_found, drop column currency_note, drop column currency_note_is_unread;
