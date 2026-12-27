-- Lets an owner rename their organization. An organization that is made at a first sign-in starts with a general name.

create policy owner_renames on app.organizations for update to app_backend
  using (
    id = (select nullif(current_setting('app.organization_id', true), '')::uuid)
    and (select app.member_role()) = 'owner'
  )
  with check (id = (select nullif(current_setting('app.organization_id', true), '')::uuid));

grant update (name) on app.organizations to app_backend;
