-- Rolls back 20261231002700_reset_and_clear.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

drop function app.clear_saved_history(uuid);
drop trigger held_row_decisions_mark on app.held_row_decisions;
create trigger held_row_decisions_mark after insert or update on app.held_row_decisions
  for each row execute function app.mark_held_row();

CREATE OR REPLACE FUNCTION app.guard_held_row_decision()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog'
AS $function$
declare
  line record;
begin
  if tg_op = 'UPDATE' and (old.voided_at is not null or new.voided_at is null
      or (to_jsonb(new) - 'voided_at' - 'voided_by') <> (to_jsonb(old) - 'voided_at' - 'voided_by')) then
    raise exception 'A decision can only be taken back, once' using errcode = 'check_violation';
  end if;
  if tg_op = 'INSERT' and new.voided_at is not null then
    raise exception 'A new decision cannot be taken back already' using errcode = 'check_violation';
  end if;
  select held.amount, held.reason, held.statement_id, statement.superseded_at, batch.report_type into line
    from app.quarantined_lines held
    join app.upload_files file on file.organization_id = held.organization_id and file.id = held.upload_file_id
    join app.upload_batches batch on batch.organization_id = file.organization_id and batch.id = file.upload_batch_id
    left join app.statements statement
      on statement.organization_id = held.organization_id and statement.id = held.statement_id
    where held.organization_id = new.organization_id and held.id = new.quarantined_line_id;
  if not found then
    raise exception 'This held row was not found' using errcode = 'check_violation';
  end if;
  if line.superseded_at is not null then
    raise exception 'The statement of this held row was replaced' using errcode = 'check_violation';
  end if;
  if tg_op = 'UPDATE' then
    return null;
  end if;
  if new.classification = 'left_out' then
    -- Any held row can be skipped. It stays saved and visible, and counts nowhere.
    if new.amount <> coalesce(line.amount, 0) then
      raise exception 'A skipped row keeps the amount that was read' using errcode = 'check_violation';
    end if;
    return null;
  end if;
  if line.statement_id is null then
    raise exception 'This held row belongs to no statement, so it can only be skipped' using errcode = 'check_violation';
  end if;
  if line.report_type = 'noon_payout_summary' then
    raise exception 'A list of payouts has no lines to classify' using errcode = 'check_violation';
  end if;
  if line.reason = 'other_marketplace' then
    raise exception 'A row of another marketplace cannot count for this account' using errcode = 'check_violation';
  end if;
  if new.kind = 'classification' then
    if line.amount is null or line.reason = 'unsupported_currency' then
      raise exception 'Without an amount that was read in AED, a row needs an amount from a member'
        using errcode = 'check_violation';
    end if;
    if new.amount <> line.amount then
      raise exception 'A classification keeps the amount that was read' using errcode = 'check_violation';
    end if;
  end if;
  return null;
end
$function$;

create or replace function app.expire_overdue_uploads() returns integer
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

create or replace function app.raw_files_to_delete(after_id uuid) returns table (file_id uuid, storage_key text)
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

create or replace function app.raw_file_is_deleted(deleted_id uuid) returns void
  language sql security definer
  set search_path = pg_catalog
as $$
  update app.upload_files as file set raw_deleted_at = now()
  from app.upload_batches as batch
  where file.id = deleted_id and file.raw_deleted_at is null
    and batch.organization_id = file.organization_id and batch.id = file.upload_batch_id
    and batch.state in ('processed', 'failed', 'cancelled', 'expired')
$$;

CREATE OR REPLACE FUNCTION app.guard_upload_batch()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog'
AS $function$
declare
  steps constant text[] := array[
    'uploaded', 'inspected', 'identified', 'mapped', 'validated', 'previewed',
    'confirmed', 'processing', 'processed'
  ];
  from_step int;
  to_step int;
begin
  if tg_op = 'INSERT' then
    if new.state <> 'uploaded' then
      raise exception 'A batch starts as uploaded, not %', new.state using errcode = 'check_violation';
    end if;
    return new;
  end if;

  if old.state = 'processed' and old.currency is not null and new.currency is not null
     and (to_jsonb(new) - 'currency') = (to_jsonb(old) - 'currency') then
    new.updated_at := now();
    return new;
  end if;
  if old.state in ('processed', 'failed', 'cancelled', 'expired') then
    raise exception 'Batch is final: %', old.state using errcode = 'check_violation';
  end if;

  from_step := array_position(steps, old.state);
  to_step := array_position(steps, new.state);
  if new.state <> old.state and not (
    coalesce(to_step = from_step + 1, false) -- an end state has no step number
    or new.state = 'failed'
    or (new.state in ('cancelled', 'expired') and from_step < array_position(steps, 'confirmed'))
  ) then
    raise exception 'Batch cannot move from % to %', old.state, new.state using errcode = 'check_violation';
  end if;

  if old.preview_fingerprint is not null and new.preview_fingerprint is distinct from old.preview_fingerprint then
    raise exception 'The preview fingerprint cannot change' using errcode = 'check_violation';
  end if;
  if old.confirmed_at is not null and (
    new.confirmed_at, new.confirmed_by, new.confirm_idempotency_key, new.confirm_request_hash
  ) is distinct from (
    old.confirmed_at, old.confirmed_by, old.confirm_idempotency_key, old.confirm_request_hash
  ) then
    raise exception 'The confirmation cannot change' using errcode = 'check_violation';
  end if;
  if new.confirmed_at is not null and old.confirmed_at is null and new.state <> 'confirmed' then
    raise exception 'A confirmation belongs to the confirmed step' using errcode = 'check_violation';
  end if;
  if from_step >= array_position(steps, 'identified')
     and new.marketplace_account_id is distinct from old.marketplace_account_id then
    raise exception 'The marketplace account cannot change after identification' using errcode = 'check_violation';
  end if;
  if from_step >= array_position(steps, 'identified') and new.currency is distinct from old.currency then
    raise exception 'The currency cannot change between reading and saving' using errcode = 'check_violation';
  end if;

  new.updated_at := now();
  return new;
end
$function$;

alter table app.upload_batches drop constraint upload_batches_state_check;
alter table app.upload_batches add constraint upload_batches_state_check check (state in (
  'uploaded', 'inspected', 'identified', 'mapped', 'validated', 'previewed',
  'confirmed', 'processing', 'processed', 'failed', 'cancelled', 'expired'
));
