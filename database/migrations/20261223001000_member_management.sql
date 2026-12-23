-- Lets the backend create organizations and manage members, and makes the database enforce the three roles.
--
-- Three functions here are security definer, which means they run with the rights of the migration role. Each one is
-- needed because row-level security cannot express the rule. They take no user or organization id as input.

-- 1. The role of the current user in the current organization, or null. A policy on organization_members cannot query
--    organization_members itself, because that recurses.
create function app.member_role() returns text
  language sql stable security definer
  set search_path = pg_catalog
as $$
  select member.role
  from app.organization_members as member
  where member.organization_id = nullif(current_setting('app.organization_id', true), '')::uuid
    and member.user_id = nullif(current_setting('app.user_id', true), '')::uuid
    and member.removed_at is null
$$;

-- 2. A new organization with the current user as its owner. The backend has no insert right on organizations.
create function app.create_organization(organization_name text) returns uuid
  language plpgsql security definer
  set search_path = pg_catalog
as $$
declare
  actor constant uuid := app.request_user_id();
  new_id uuid;
begin
  if actor is null then
    raise exception 'app.user_id is not set' using errcode = 'insufficient_privilege';
  end if;
  insert into app.organizations (name) values (btrim(organization_name)) returning id into new_id;
  insert into app.organization_members (organization_id, user_id, role) values (new_id, actor, 'owner');
  return new_id;
end
$$;

-- 3. Removing a member ends their sessions in that organization. The owner who removes them cannot see those sessions.
create function app.end_sessions_of_removed_member() returns trigger
  language plpgsql security definer
  set search_path = pg_catalog
as $$
begin
  update app.sessions set revoked_at = now()
  where organization_id = new.organization_id and user_id = new.user_id and revoked_at is null;
  return null;
end
$$;
create trigger organization_members_end_sessions after update on app.organization_members
  for each row when (old.removed_at is null and new.removed_at is not null)
  execute function app.end_sessions_of_removed_member();

-- An organization always keeps an active owner. The lock makes two owners who remove each other take turns.
create function app.guard_member() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
begin
  if old.role = 'owner' and old.removed_at is null and (new.role <> 'owner' or new.removed_at is not null) then
    perform pg_advisory_xact_lock(hashtextextended(old.organization_id::text, 0));
    if not exists (
      select from app.organization_members as other
      where other.organization_id = old.organization_id and other.id <> old.id
        and other.role = 'owner' and other.removed_at is null
    ) then
      raise exception 'An organization needs an owner' using errcode = 'check_violation';
    end if;
  end if;
  return new;
end
$$;
create trigger organization_members_guard before update on app.organization_members
  for each row execute function app.guard_member();

-- Every active member sees who else is in the organization. Only an owner changes it.
create policy fellow_members on app.organization_members for select to app_backend
  using (
    organization_id = (select nullif(current_setting('app.organization_id', true), '')::uuid)
    and (select app.member_role()) is not null
  );
create policy owner_adds_members on app.organization_members for insert to app_backend
  with check (
    organization_id = (select nullif(current_setting('app.organization_id', true), '')::uuid)
    and (select app.member_role()) = 'owner'
  );
create policy owner_changes_members on app.organization_members for update to app_backend
  using (
    organization_id = (select nullif(current_setting('app.organization_id', true), '')::uuid)
    and (select app.member_role()) = 'owner'
  )
  with check (organization_id = (select nullif(current_setting('app.organization_id', true), '')::uuid));

-- A viewer cannot write, even if the backend forgets to check. These come on top of tenant_isolation.
-- audit_events is left out, because what a viewer does is recorded too.
do $$
declare
  target text;
begin
  foreach target in array array[
    'marketplace_accounts', 'upload_batches', 'upload_files', 'column_mappings',
    'statements', 'statement_lines', 'order_lines', 'payouts', 'payout_confirmations', 'quarantined_lines',
    'products', 'product_listings', 'product_costs', 'expenses', 'expense_revisions', 'calculation_runs'
  ] loop
    execute format($policy$
      create policy viewer_cannot_insert on app.%I as restrictive for insert to app_backend
        with check ((select app.member_role()) in ('owner', 'accountant'))
    $policy$, target);
    execute format($policy$
      create policy viewer_cannot_update on app.%I as restrictive for update to app_backend
        using (true)
        with check ((select app.member_role()) in ('owner', 'accountant'))
    $policy$, target);
  end loop;
end
$$;

revoke all on function
  app.member_role(), app.create_organization(text), app.end_sessions_of_removed_member(), app.guard_member()
from public;
grant execute on function app.member_role(), app.create_organization(text) to app_backend;
grant insert (organization_id, user_id, role) on app.organization_members to app_backend;
grant update (role, removed_at) on app.organization_members to app_backend;
