-- Gate S, on the hosted database: what app_backend and the keys of Supabase's Data API can reach. Prints names of settings
-- only, never data. Changes nothing. Any failure stops with an error.
\set ON_ERROR_STOP on
\pset tuples_only on
\pset format unaligned

create function pg_temp.expect_none(rule text, offenders text[]) returns text language plpgsql as $$
begin
  if cardinality(offenders) > 0 then
    raise exception 'FAILED: %: %', rule, array_to_string(offenders, ', ');
  end if;
  return 'ok  ' || rule;
end
$$;

-- What anybody can read in every PostgreSQL (public catalogs, extension views) holds no data of ours.
create temp view other_relations as
  select c.oid, n.nspname::text as schema, n.nspname || '.' || c.relname as name
  from pg_class c join pg_namespace n on n.oid = c.relnamespace
  where c.relkind in ('r', 'p', 'v', 'm', 'f') and n.nspname not in ('app', 'pg_catalog', 'information_schema') and n.nspname !~ '^pg_'
    and not exists (select from pg_depend d where d.classid = 'pg_class'::regclass and d.objid = c.oid and d.deptype = 'e');

select pg_temp.expect_none('app_backend can read and change nothing outside its schema', array(
  select name from other_relations
  where has_schema_privilege('app_backend', schema, 'USAGE')
    and (has_table_privilege('app_backend', oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE')
      or has_any_column_privilege('app_backend', oid, 'SELECT, INSERT, UPDATE'))));
select pg_temp.expect_none('app_backend can create nothing', array(
  select nspname::text from pg_namespace
  where nspname !~ '^pg_' and has_schema_privilege('app_backend', oid, 'CREATE')));

-- A publishable key works as anon, a signed-in person as authenticated, and both through the role authenticator.
select pg_temp.expect_none('the Data API roles cannot enter app, app_migrations or outreach', array(
  select r.rolname || ' on ' || n.nspname from pg_roles r cross join pg_namespace n
  where r.rolname in ('anon', 'authenticated', 'service_role', 'authenticator')
    and n.nspname in ('app', 'app_migrations', 'outreach') and has_schema_privilege(r.oid, n.oid, 'USAGE, CREATE')));
select pg_temp.expect_none('the Data API roles have no right to any table or view there', array(
  select r.rolname || ' on ' || c.oid::regclass from pg_roles r cross join pg_class c
  where r.rolname in ('anon', 'authenticated', 'service_role', 'authenticator') and c.relkind in ('r', 'p', 'v')
    and c.relnamespace in (select oid from pg_namespace where nspname in ('app', 'app_migrations', 'outreach'))
    and has_table_privilege(r.oid, c.oid, 'SELECT, INSERT, UPDATE, DELETE')));
select pg_temp.expect_none('the schema public holds nothing for the Data API to show', array(
  select name from other_relations where schema = 'public'
  union all
  select p.oid::regprocedure::text from pg_proc p where p.pronamespace = 'public'::regnamespace
    and not exists (select from pg_depend d where d.classid = 'pg_proc'::regclass and d.objid = p.oid and d.deptype = 'e')));
select pg_temp.expect_none('the Data API does not expose our schemas', array(
  select setting from pg_roles, unnest(rolconfig) as setting
  where rolname = 'authenticator' and setting ~ '^pgrst\.db_schemas=.*\m(app|app_migrations|outreach)\M'));

-- And tried for real, as a publishable key would arrive
begin;
set local role anon;
do $$
begin
  perform from app.expenses;
  raise exception 'FAILED: anon could read app.expenses';
exception when insufficient_privilege then null;
end
$$;
select 'ok  anon is refused when it tries to read app.expenses';
rollback;

select to_regclass('storage.buckets') is not null as has_storage \gset
\if :has_storage
  select pg_temp.expect_none('no bucket is public', array(select id::text from storage.buckets where public));
  select pg_temp.expect_none('no policy opens the stored files to the Data API roles', array(
    select policyname::text from pg_policies where schemaname = 'storage' and tablename in ('objects', 'buckets')));
  select pg_temp.expect_none('row-level security protects the stored files', array(
    select relname::text from pg_class where oid = 'storage.objects'::regclass and not relrowsecurity));
\endif
select 'all checks passed';
