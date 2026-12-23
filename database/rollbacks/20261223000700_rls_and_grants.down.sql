-- Rolls back 20261223000700_rls_and_grants.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

-- Rights go first, so app_backend never has access without policies.
revoke all on all tables in schema app from app_backend;
revoke all on all functions in schema app from app_backend;
revoke all on schema app from app_backend;

do $$
declare
  target record;
begin
  for target in select tablename, policyname from pg_policies where schemaname = 'app' loop
    execute format('drop policy %I on app.%I', target.policyname, target.tablename);
  end loop;
  for target in select tablename from pg_tables where schemaname = 'app' loop
    execute format('alter table app.%I no force row level security', target.tablename);
    execute format('alter table app.%I disable row level security', target.tablename);
  end loop;
end
$$;
