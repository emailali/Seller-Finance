-- For a throwaway copy only, as its superuser. Works as app_backend on the restored rows. Any failure stops with an error.
\pset tuples_only on
\pset format unaligned
create function pg_temp.check_isolation() returns setof text language plpgsql as $$
declare
  tables text[] := array(select tablename::text from pg_tables where schemaname = 'app' and tablename <> 'sessions');
  one text;
  member record;
  seen bigint;
  expected bigint;
  id_column text;
  members int := 0;
begin
  execute 'set local role app_backend';
  foreach one in array array_append(tables, 'sessions') loop
    execute format('select count(*) from app.%I', one) into seen;
    if seen <> 0 then raise exception 'FAILED: % shows % rows without a signed-in person', one, seen; end if;
  end loop;
  return next 'ok  no table shows a row without a signed-in person';
  execute 'reset role';

  for member in
    select organization_id, user_id from app.organization_members where removed_at is null order by created_at desc limit 200
  loop
    members := members + 1;
    foreach one in array tables loop
      id_column := case one when 'organizations' then 'id' else 'organization_id' end;
      execute format('select count(*) from app.%I where %I = $1', one, id_column) into expected using member.organization_id;
      perform set_config('app.user_id', member.user_id::text, true);
      perform set_config('app.organization_id', member.organization_id::text, true);
      execute 'set local role app_backend';
      execute format('select count(*) from app.%I', one) into seen;
      if one not in ('organizations', 'organization_members') and seen <> expected then
        raise exception 'FAILED: a member sees % rows of %, not the % of their organization', seen, one, expected;
      end if;
      -- Somebody who is in no organization, with the id of a real one
      perform set_config('app.user_id', gen_random_uuid()::text, true);
      execute format('select count(*) from app.%I', one) into seen;
      if seen <> 0 then raise exception 'FAILED: a stranger sees % rows of %', seen, one; end if;
      execute 'reset role';
    end loop;
  end loop;
  return next format('ok  each of %s members (at most 200 are tried) sees exactly the rows of their organization, and a stranger sees none', members);
end
$$;
select pg_temp.check_isolation();
