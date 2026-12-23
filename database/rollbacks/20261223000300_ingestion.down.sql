-- Rolls back 20261223000300_ingestion.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

drop table app.column_mappings;
drop table app.upload_files;
drop table app.upload_batches;
drop function app.mapping_is_allowed(jsonb);
drop function app.guard_upload_file();
drop function app.guard_upload_batch();
