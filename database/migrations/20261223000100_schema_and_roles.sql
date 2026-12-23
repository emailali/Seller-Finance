-- Schema, restricted role, shared types and helpers.
-- Run as the migration role (on Supabase: postgres). Never as app_backend.

create schema app;
comment on schema app is 'Tenant data. Must never be added to the exposed schemas of the Supabase Data API.';
revoke all on schema app from public;

-- The backend role. It has no password here, so it cannot log in with one until an operator sets it.
do $$
begin
  if not exists (select from pg_roles where rolname = 'app_backend') then
    create role app_backend login noinherit nosuperuser nobypassrls nocreatedb nocreaterole noreplication;
  elsif exists (
    select from pg_roles
    where rolname = 'app_backend' and (rolsuper or rolbypassrls or rolcreaterole or rolcreatedb or rolreplication)
  ) then
    raise exception 'app_backend already exists with unsafe attributes. Fix the role before migrating.';
  end if;
end
$$;

alter role app_backend set search_path = app, pg_catalog;
alter role app_backend set statement_timeout = '30s';
alter role app_backend set idle_in_transaction_session_timeout = '60s';

-- NaN passes a "greater than zero" check in PostgreSQL, so every money type refuses it.
create domain app.statement_amount as numeric(18, 4) check (value <> 'NaN'::numeric);
create domain app.expense_amount as numeric(14, 2) check (value <> 'NaN'::numeric);

-- Letters, digits, dash and underscore only. An email address, a name or a formatted phone number does not fit.
create domain app.marketplace_ref as text check (value ~ '^[A-Za-z0-9_-]{1,64}$');
create domain app.sha256_hex as text check (value ~ '^[0-9a-f]{64}$');

create function app.uae_today() returns date
  language sql stable
  set search_path = pg_catalog
  return (now() at time zone 'Asia/Dubai')::date;

create function app.request_user_id() returns uuid
  language sql stable
  set search_path = pg_catalog
  return nullif(current_setting('app.user_id', true), '')::uuid;

-- For append-only tables. Holds for every role, including the table owner.
create function app.refuse_change() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
begin
  raise exception '% is append-only', tg_table_name using errcode = 'restrict_violation';
end
$$;
