-- One line for each table: its name, the number of rows and a checksum of all of them. Prints no data. Changes nothing.
set timezone = 'UTC';
set datestyle = 'ISO';
set extra_float_digits = 1;
select format(
  $query$select %L || ' ' || count(*) || ' ' || coalesce(md5(string_agg(md5(t::text), '' order by md5(t::text) collate "C")), '-')
         from %I.%I as t;$query$,
  schemaname || '.' || tablename, schemaname, tablename)
from pg_tables where schemaname in ('app', 'app_migrations', 'outreach')
order by schemaname, tablename
\gexec
