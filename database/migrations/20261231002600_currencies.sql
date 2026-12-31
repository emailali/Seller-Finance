-- Any currency of ISO 4217, one for each upload, as a member confirmed it.
--
-- upload_batches.currency says what the amounts of an upload are in now, and it is the only column that a query asks.
-- The currency next to an amount stays what it was when the row was saved. So a correction changes one row and no
-- amount, and nothing can count twice. The app converts nothing and never adds two currencies.
alter table app.upload_batches
  add column currency char(3) check (currency ~ '^[A-Z]{3}$'),
  add column currency_found char(3) check (currency_found ~ '^[A-Z]{3}$'),
  add column currency_note text check (char_length(currency_note) between 1 and 200 and currency_note !~ '@'),
  add column currency_note_is_unread boolean not null default false;
comment on column app.upload_batches.currency is
  'What the amounts are in, as a member confirmed it. Empty for a report without amounts.';
comment on column app.upload_batches.currency_found is 'What the files name, if they name one currency.';
comment on column app.upload_batches.currency_note is 'What the files say about the currency, as printed. Only shown.';
comment on column app.upload_batches.currency_note_is_unread is 'Some of that text names no currency.';
grant update (currency, currency_found, currency_note, currency_note_is_unread) on app.upload_batches to app_backend;

alter table app.upload_batches drop constraint upload_batches_member_currency_check;
alter table app.upload_batches add constraint upload_batches_member_currency_check check (member_currency ~ '^[A-Z]{3}$');
comment on column app.upload_batches.member_currency is 'What the member said at Identify, if the files name no currency or if that is wrong. Empty if the app found it.';

-- Until today every amount was in AED. The trigger lets no saved upload change, so it rests for this one statement.
-- Fails, and does not pass over rows, if row-level security would hide them from this role.
set local row_security = off;
alter table app.upload_batches disable trigger upload_batches_guard;
update app.upload_batches set currency = 'AED', currency_found = case when member_currency is null then 'AED'::char(3) end
  where state in ('identified', 'mapped', 'validated', 'previewed', 'confirmed', 'processing', 'processed');
alter table app.upload_batches enable trigger upload_batches_guard;

do $$
declare
  one record;
begin
  for one in
    select con.conrelid::regclass as of_table, con.conname
    from pg_constraint con
    where con.contype = 'c' and con.connamespace = 'app'::regnamespace
      and con.conrelid in ('app.statements'::regclass, 'app.order_lines'::regclass, 'app.statement_lines'::regclass,
        'app.payouts'::regclass, 'app.payout_confirmations'::regclass, 'app.product_costs'::regclass,
        'app.side_records'::regclass, 'app.expenses'::regclass)
      and pg_get_constraintdef(con.oid) ~ 'currency = ''AED'''
  loop
    execute format('alter table %s drop constraint %I', one.of_table, one.conname);
    execute format('alter table %s add constraint %I check (currency ~ ''^[A-Z]{3}$'')', one.of_table, one.conname);
  end loop;
end
$$;
alter table app.order_lines alter column currency drop not null; -- an export of orders can have no amounts
-- No currency is assumed any more: whoever saves an amount has to say it.
alter table app.product_costs alter column currency drop default;
alter table app.payout_confirmations alter column currency drop default;
alter table app.expenses alter column currency drop default;
grant update (currency) on app.expenses to app_backend;

-- One live cost and one live confirmation in each currency. After a correction, the ones of the other currency rest.
drop index app.product_costs_one_live_idx;
create unique index product_costs_one_live_idx
  on app.product_costs (organization_id, product_id, currency, effective_from) where voided_at is null;
drop index app.payout_confirmations_one_live_idx;
create unique index payout_confirmations_one_live_idx
  on app.payout_confirmations (organization_id, marketplace_account_id, payout_ref, currency) where voided_at is null;

-- A saved upload stays final, but for its currency.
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

  if old.state = 'processed' and old.currency is not null and new.currency is not null
     and (to_jsonb(new) - 'currency') = (to_jsonb(old) - 'currency') then
    new.updated_at := now();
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
  if from_step >= array_position(steps, 'identified') and new.currency is distinct from old.currency then
    raise exception 'The currency cannot change between reading and saving' using errcode = 'check_violation';
  end if;

  new.updated_at := now();
  return new;
end
$$;
