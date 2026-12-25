-- Bank confirmations belong to an account and a payout number, and no longer to one import of it (Day 24).
--
-- A rebuild or a newer import saves its payouts again under new ids. With only payout_id, what a member confirmed would
-- silently be lost. And a statement without a stated total has no row in app.payouts, but its deposit still arrives.
alter table app.payout_confirmations
  alter column payout_id drop not null,
  add column marketplace_account_id uuid,
  add column payout_ref app.marketplace_ref,
  add column statement_id uuid;

-- The same number that backend/app/payouts.py works out from a saved statement.
update app.payout_confirmations as confirmation
set marketplace_account_id = statement.marketplace_account_id,
    payout_ref = payout.payout_ref,
    statement_id = statement.id
from app.payouts as payout
join app.statements as statement
  on statement.organization_id = payout.organization_id and statement.id = payout.statement_id
where payout.organization_id = confirmation.organization_id and payout.id = confirmation.payout_id;

alter table app.payout_confirmations
  alter column marketplace_account_id set not null,
  alter column payout_ref set not null,
  alter column statement_id set not null,
  add foreign key (organization_id, marketplace_account_id)
    references app.marketplace_accounts (organization_id, id) on delete restrict,
  add foreign key (organization_id, statement_id)
    references app.statements (organization_id, id) on delete restrict,
  add constraint payout_confirmations_not_negative check (bank_amount >= 0);

drop index app.payout_confirmations_one_live_idx;
create unique index payout_confirmations_one_live_idx
  on app.payout_confirmations (organization_id, marketplace_account_id, payout_ref) where voided_at is null;
create index payout_confirmations_number_idx
  on app.payout_confirmations (organization_id, marketplace_account_id, payout_ref);
create index payout_confirmations_statement_idx on app.payout_confirmations (organization_id, statement_id);

comment on column app.payout_confirmations.payout_ref is
  'The payout or settlement number. With the account it names one deposit, whichever import states it.';
comment on column app.payout_confirmations.statement_id is
  'The statement that the member saw when they confirmed. A newer import can have replaced it since.';
comment on column app.payout_confirmations.payout_id is
  'The payout that the report stated. Empty if the report states none.';

-- A confirmation is about a statement of the same account, and it can only be taken back, once.
create function app.guard_payout_confirmation() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
begin
  if tg_op = 'UPDATE' and (old.voided_at is not null or new.voided_at is null
      or (to_jsonb(new) - 'voided_at' - 'voided_by') <> (to_jsonb(old) - 'voided_at' - 'voided_by')) then
    raise exception 'A confirmation can only be taken back, once' using errcode = 'check_violation';
  end if;
  if tg_op = 'INSERT' and new.voided_at is not null then
    raise exception 'A new confirmation cannot be taken back already' using errcode = 'check_violation';
  end if;
  if tg_op = 'INSERT' and not exists (
    select from app.statements statement
    where statement.organization_id = new.organization_id and statement.id = new.statement_id
      and statement.marketplace_account_id = new.marketplace_account_id
      and (new.payout_id is null or exists (
        select from app.payouts payout
        where payout.organization_id = new.organization_id and payout.id = new.payout_id
          and payout.statement_id = new.statement_id
      ))
  ) then
    raise exception 'This statement is of another account' using errcode = 'check_violation';
  end if;
  return null;
end
$$;
-- After the write, so that row-level security has the first word.
create trigger payout_confirmations_guard after insert or update on app.payout_confirmations
  for each row execute function app.guard_payout_confirmation();

revoke all on function app.guard_payout_confirmation() from public;
do $$
declare
  api_role text;
begin
  for api_role in
    select rolname from pg_roles where rolname in ('anon', 'authenticated', 'service_role', 'authenticator')
  loop
    execute format('revoke all on function app.guard_payout_confirmation() from %I', api_role);
  end loop;
end
$$;
