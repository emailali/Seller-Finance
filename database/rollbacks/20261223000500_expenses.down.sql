-- Rolls back 20261223000500_expenses.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

drop view app.live_expenses;
drop table app.expense_revisions;
drop table app.expenses;
drop function app.record_expense_revision();
drop function app.guard_expense();
