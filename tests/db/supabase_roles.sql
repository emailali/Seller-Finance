-- Plain PostgreSQL only: the roles that Supabase creates, so the tests can prove they are locked out.
-- Run before the migrations.
create role anon nologin noinherit;
create role authenticated nologin noinherit;
create role service_role nologin noinherit bypassrls;
