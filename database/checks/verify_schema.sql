-- Checks the finished schema against the approved rules. Changes nothing. Any failure stops with an error.
\set ON_ERROR_STOP on

create function pg_temp.expect_none(rule text, offenders text[]) returns text language plpgsql as $$
begin
  if cardinality(offenders) > 0 then
    raise exception 'FAILED: %: %', rule, array_to_string(offenders, ', ');
  end if;
  return 'ok  ' || rule;
end
$$;
\pset tuples_only on
\pset format unaligned

create temp view app_tables as
  select c.oid, c.relname::text as name, c.relowner, c.relrowsecurity, c.relforcerowsecurity
  from pg_class c where c.relnamespace = 'app'::regnamespace and c.relkind in ('r', 'p');

select pg_temp.expect_none('there are 22 tables',
  case when count(*) = 22 then '{}' else array[count(*)::text] end) from app_tables;
select pg_temp.expect_none('row-level security is enabled and forced',
  array(select name from app_tables where not (relrowsecurity and relforcerowsecurity)));
select pg_temp.expect_none('every table has a policy',
  array(select name from app_tables where not exists (select from pg_policy where polrelid = app_tables.oid)));
select pg_temp.expect_none('policies are for app_backend only', array(
  select tablename || '.' || policyname from pg_policies
  where schemaname = 'app' and roles <> array['app_backend']::name[]));
select pg_temp.expect_none('tenant policies require an active membership, for reads and writes', array(
  select name from app_tables where name not in ('organizations', 'organization_members', 'sessions') and not exists (
    select from pg_policies where schemaname = 'app' and tablename = name and cmd = 'ALL' and qual = with_check
      and qual ~ 'organization_members' and qual ~ 'app\.organization_id' and qual ~ 'app\.user_id'
      and qual ~ 'removed_at IS NULL')));
select pg_temp.expect_none('every tenant table has organization_id not null', array(
  select name from app_tables where name not in ('organizations', 'sessions') and not exists (
    select from pg_attribute where attrelid = app_tables.oid and attname = 'organization_id' and attnotnull)));
select pg_temp.expect_none('every tenant table has unique (organization_id, id)', array(
  select name from app_tables where name not in ('organizations', 'sessions') and not exists (
    select from pg_constraint where conrelid = app_tables.oid
      and pg_get_constraintdef(pg_constraint.oid) = 'UNIQUE (organization_id, id)')));
select pg_temp.expect_none('every primary key is a uuid', array(
  select name from app_tables where not exists (
    select from pg_constraint k join pg_attribute a on a.attrelid = k.conrelid and k.conkey = array[a.attnum]
    where k.conrelid = app_tables.oid and k.contype = 'p' and a.atttypid = 'uuid'::regtype)));
select pg_temp.expect_none('foreign keys start with organization_id and restrict deletes', array(
  select conname::text from pg_constraint
  where connamespace = 'app'::regnamespace and contype = 'f' and (
    confdeltype <> 'r'
    or pg_get_constraintdef(oid) !~ '^FOREIGN KEY \(organization_id(\) REFERENCES app\.organizations\(id\)|, \w+\) REFERENCES app\.\w+\(organization_id, )')));
select pg_temp.expect_none('every foreign key has an index', array(
  select conname::text from pg_constraint k
  where connamespace = 'app'::regnamespace and contype = 'f' and not exists (
    select from pg_index i where i.indrelid = k.conrelid and i.indpred is null
      and (i.indkey::int2[])[0:cardinality(k.conkey) - 1] = k.conkey)));
select pg_temp.expect_none('no float or money columns', array(
  select table_name || '.' || column_name from information_schema.columns
  where table_schema = 'app' and data_type in ('real', 'double precision', 'money')));
select pg_temp.expect_none('treatment has no default', array(
  select column_name::text from information_schema.columns
  where table_schema = 'app' and table_name = 'expenses' and column_name = 'treatment' and column_default is not null));
select pg_temp.expect_none('no column looks like buyer data or a raw row', array(
  select table_name || '.' || column_name from information_schema.columns
  where table_schema = 'app' and column_name ~ '(buyer|customer|recipient|email|phone|address|raw_row|raw_line|raw_data)'));
select pg_temp.expect_none('app_backend can log in and has no special power', array(
  select 'app_backend'::text where not exists (
    select from pg_roles where rolname = 'app_backend' and rolcanlogin
      and not (rolsuper or rolbypassrls or rolcreaterole or rolcreatedb or rolreplication or rolinherit))));
select pg_temp.expect_none('app_backend is a member of no role', array(
  select roleid::regrole::text from pg_auth_members where member = 'app_backend'::regrole));
select pg_temp.expect_none('app_backend owns nothing', array(
  select relname::text from pg_class where relowner = 'app_backend'::regrole
  union all select nspname::text from pg_namespace where nspowner = 'app_backend'::regrole));
select pg_temp.expect_none('app_backend cannot delete or truncate anything', array(
  select name from app_tables where has_table_privilege('app_backend', oid, 'DELETE, TRUNCATE, REFERENCES, TRIGGER')));
select pg_temp.expect_none('append-only tables cannot be updated', array(
  select name from app_tables where name in ('expense_revisions', 'audit_events')
    and has_any_column_privilege('app_backend', oid, 'UPDATE')));
select pg_temp.expect_none('only the name of an organization and the role and removal of a member can change', array(
  select a.attrelid::regclass || '.' || a.attname from pg_attribute a
  where a.attnum > 0 and (
    (a.attrelid = 'app.organizations'::regclass
      and (has_column_privilege('app_backend', a.attrelid, a.attnum, 'INSERT')
        or a.attname <> 'name' and has_column_privilege('app_backend', a.attrelid, a.attnum, 'UPDATE')))
    or (a.attrelid = 'app.organization_members'::regclass and a.attname not in ('role', 'removed_at')
      and has_column_privilege('app_backend', a.attrelid, a.attnum, 'UPDATE')))));
select pg_temp.expect_none('a viewer cannot write to any tenant table except audit_events', array(
  select name from app_tables
  where name not in ('organizations', 'organization_members', 'sessions', 'audit_events') and (
    select count(*) from pg_policies
    where schemaname = 'app' and tablename = name and permissive = 'RESTRICTIVE' and cmd in ('INSERT', 'UPDATE')
      and with_check ~ 'member_role' and with_check !~ 'viewer'
  ) <> 2));
select pg_temp.expect_none('sessions hold no raw token', array(
  select column_name::text from information_schema.columns
  where table_schema = 'app' and table_name = 'sessions' and column_name ~ 'token' and column_name !~ '_hash$'));
select pg_temp.expect_none('public and API roles have no rights in app', array(
  select r.rolname || ' on schema' from pg_roles r
    where r.rolname in ('anon', 'authenticated', 'service_role', 'authenticator')
      and has_schema_privilege(r.oid, 'app', 'USAGE, CREATE')
  union all
  select a.grantee::regrole::text || ' on ' || c.relname
    from pg_class c, aclexplode(c.relacl) a
    where c.relnamespace = 'app'::regnamespace and a.grantee not in (c.relowner, 'app_backend'::regrole)
  union all
  select p.proname::text from pg_proc p
    where p.pronamespace = 'app'::regnamespace
      and (p.proacl is null or exists (select from aclexplode(p.proacl) a where a.grantee = 0))));
select pg_temp.expect_none('only the nine reviewed functions are security definer', array(
  select proname::text from pg_proc where pronamespace = 'app'::regnamespace and prosecdef
    and proname not in ('member_role', 'create_organization', 'end_sessions_of_removed_member', 'expire_overdue_uploads',
      'raw_files_to_delete', 'raw_file_is_deleted', 'unexpected_raw_files', 'raw_files_are_late',
      'clear_saved_history')));
select pg_temp.expect_none('every function fixes its search_path', array(
  select proname::text from pg_proc where pronamespace = 'app'::regnamespace
    and not coalesce(array_to_string(proconfig, ',') ~ 'search_path=', false)));
select pg_temp.expect_none('views run with the rights of the caller', array(
  select relname::text from pg_class where relnamespace = 'app'::regnamespace and relkind = 'v'
    and not coalesce('security_invoker=true' = any (reloptions), false)));
select pg_temp.expect_none('leads are closed: app_backend can add one and read none', array(
  select 'app_backend on ' || c.relname from pg_class c
    where c.relnamespace = 'outreach'::regnamespace and c.relkind in ('r', 'p', 'v')
      and (has_table_privilege('app_backend', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE')
        or has_any_column_privilege('app_backend', c.oid, 'SELECT, INSERT, UPDATE') or not c.relrowsecurity)
  union all
  select r.rolname || ' on schema outreach' from pg_roles r
    where r.rolname in ('anon', 'authenticated', 'service_role', 'authenticator')
      and has_schema_privilege(r.oid, 'outreach', 'USAGE, CREATE')
  union all
  select p.proname::text from pg_proc p where p.pronamespace = 'outreach'::regnamespace
    and (p.proname not in ('save_lead', 'lead_was_emailed') or p.proacl is null
      or not coalesce(array_to_string(p.proconfig, ',') ~ 'search_path=', false)
      or exists (select from aclexplode(p.proacl) a where a.grantee not in (p.proowner, 'app_backend'::regrole)))));
