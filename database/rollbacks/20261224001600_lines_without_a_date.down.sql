-- Rolls back 20261224001600_lines_without_a_date.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

alter table app.statement_lines drop constraint statement_lines_time_has_day;
alter table app.statement_lines alter column posted_on set not null;
