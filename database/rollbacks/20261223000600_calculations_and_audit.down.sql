-- Rolls back 20261223000600_calculations_and_audit.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

drop table app.audit_events;
drop table app.calculation_runs;
drop function app.guard_calculation_run();
