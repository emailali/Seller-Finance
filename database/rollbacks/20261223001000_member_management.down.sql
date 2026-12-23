-- Rolls back 20261223001000_member_management.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

revoke insert (organization_id, user_id, role), update (role, removed_at) on app.organization_members from app_backend;

do $$
declare
  target record;
begin
  for target in
    select tablename, policyname from pg_policies
    where schemaname = 'app' and policyname in (
      'fellow_members', 'owner_adds_members', 'owner_changes_members', 'viewer_cannot_insert', 'viewer_cannot_update'
    )
  loop
    execute format('drop policy %I on app.%I', target.policyname, target.tablename);
  end loop;
end
$$;

drop trigger organization_members_guard on app.organization_members;
drop trigger organization_members_end_sessions on app.organization_members;
drop function app.guard_member();
drop function app.end_sessions_of_removed_member();
drop function app.create_organization(text);
drop function app.member_role();
