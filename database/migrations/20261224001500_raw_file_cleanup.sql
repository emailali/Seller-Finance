-- Lets the backend delete overdue raw files of every organization, without letting it see anyone's data.
--
-- The cleanup works for no user, so row-level security shows it nothing. These five functions are its only way in. They
-- run with the rights of the migration role. They take no user or organization id, and give back nothing except ids,
-- storage keys and counts of files that must go. No amount, name or report can be reached through them.

-- 1. Ends uploads that were left open too long. One without files ends after 24 hours as well.
--    `skip locked` leaves out an upload that is receiving or saving something right now. The next run takes it.
create function app.expire_overdue_uploads() returns integer
  language sql security definer
  set search_path = pg_catalog
as $$
  with overdue as (
    select batch.id
    from app.upload_batches as batch
    where batch.state not in ('processed', 'failed', 'cancelled', 'expired')
      and case
        when exists (
          select from app.upload_files as file
          where file.organization_id = batch.organization_id and file.upload_batch_id = batch.id
            and file.raw_deleted_at is null
        ) then exists (
          select from app.upload_files as file
          where file.organization_id = batch.organization_id and file.upload_batch_id = batch.id
            and file.raw_deleted_at is null and file.raw_expires_at <= now()
        )
        else batch.created_at <= now() - interval '24 hours'
      end
    order by batch.id
    limit 500
    for update of batch skip locked
  ), ended as (
    update app.upload_batches as batch
    -- Confirm moves through its states in one transaction, so nobody should ever see one of them. If it does happen,
    -- the files must still go, and such an upload can only fail.
    set state = case when batch.state in ('confirmed', 'processing') then 'failed' else 'expired' end,
        failure_code = case when batch.state in ('confirmed', 'processing') then 'interrupted' end
    from overdue
    where batch.id = overdue.id
    returning batch.organization_id, batch.id, batch.state
  ), recorded as (
    insert into app.audit_events (organization_id, event_type, entity_type, entity_id)
    select organization_id, 'upload.' || state, 'upload_batch', id from ended
    returning 1
  )
  select count(*)::integer from recorded
$$;

-- 2. Files that must go: all that are left of an upload that has ended. An open upload can still store a file, so it has
--    to end first. Ordered by id, so that a file that cannot be deleted never blocks the ones after it.
create function app.raw_files_to_delete(after_id uuid) returns table (file_id uuid, storage_key text)
  language sql stable security definer
  set search_path = pg_catalog
as $$
  select file.id, file.storage_key
  from app.upload_files as file
  join app.upload_batches as batch
    on batch.organization_id = file.organization_id and batch.id = file.upload_batch_id
  where file.raw_deleted_at is null
    and batch.state in ('processed', 'failed', 'cancelled', 'expired')
    and (after_id is null or file.id > after_id)
  order by file.id
  limit 500
$$;

-- 3. Called after the store has confirmed the deletion.
create function app.raw_file_is_deleted(deleted_id uuid) returns void
  language sql security definer
  set search_path = pg_catalog
as $$
  update app.upload_files as file set raw_deleted_at = now()
  from app.upload_batches as batch
  where file.id = deleted_id and file.raw_deleted_at is null
    and batch.organization_id = file.organization_id and batch.id = file.upload_batch_id
    and batch.state in ('processed', 'failed', 'cancelled', 'expired')
$$;

-- 4. Which of these stored files does no upload know, or believe to be deleted?
create function app.unexpected_raw_files(stored_keys text[]) returns setof text
  language sql stable security definer
  set search_path = pg_catalog
as $$
  select stored.key
  from unnest(stored_keys) as stored (key)
  where not exists (
    select from app.upload_files as file where file.storage_key = stored.key and file.raw_deleted_at is null
  )
$$;

-- 5. True if a file outlived its limit by more than an hour, for whatever reason.
create function app.raw_files_are_late() returns boolean
  language sql stable security definer
  set search_path = pg_catalog
as $$
  select exists (
    select from app.upload_files as file
    where file.raw_deleted_at is null and file.raw_expires_at <= now() - interval '1 hour'
  )
$$;

revoke all on function
  app.expire_overdue_uploads(), app.raw_files_to_delete(uuid), app.raw_file_is_deleted(uuid),
  app.unexpected_raw_files(text[]), app.raw_files_are_late()
from public;
grant execute on function
  app.expire_overdue_uploads(), app.raw_files_to_delete(uuid), app.raw_file_is_deleted(uuid),
  app.unexpected_raw_files(text[]), app.raw_files_are_late()
to app_backend;
