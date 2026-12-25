-- Rolls back 20261225002000_payout_confirmations_by_number.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

drop trigger payout_confirmations_guard on app.payout_confirmations;
drop function app.guard_payout_confirmation();
drop index app.payout_confirmations_one_live_idx;
drop index app.payout_confirmations_number_idx;
drop index app.payout_confirmations_statement_idx;
alter table app.payout_confirmations
  drop constraint payout_confirmations_not_negative,
  drop column marketplace_account_id,
  drop column payout_ref,
  drop column statement_id,
  alter column payout_id set not null;
create unique index payout_confirmations_one_live_idx
  on app.payout_confirmations (organization_id, payout_id) where voided_at is null;
