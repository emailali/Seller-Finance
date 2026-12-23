-- Rolls back 20261223000800_membership_in_tenant_policies.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

-- Back to the policies of 20261223000700, which trust app.organization_id.
do $$
declare
  target text;
  chosen_organization constant text :=
    $expression$organization_id = (select nullif(current_setting('app.organization_id', true), '')::uuid)$expression$;
begin
  for target in select tablename from pg_policies where schemaname = 'app' and policyname = 'tenant_isolation' loop
    execute format(
      'alter policy tenant_isolation on app.%I using (%s) with check (%s)',
      target, chosen_organization, chosen_organization
    );
  end loop;
end
$$;
