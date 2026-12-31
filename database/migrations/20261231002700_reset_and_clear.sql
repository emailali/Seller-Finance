-- Two ways to undo what was saved, for the controls at the end of Uploads & Rebuild.
--
-- reset: one upload. A saved one keeps its rows, but they are marked as replaced and count nowhere, and the state says
-- so. One that is not saved yet goes back to its files, and everything that was read or chosen is forgotten.
-- clear_saved_history: every upload that has ended, of one marketplace account or of the workspace, is really deleted.
alter table app.upload_batches drop constraint upload_batches_state_check;
alter table app.upload_batches add constraint upload_batches_state_check check (state in (
  'uploaded', 'inspected', 'identified', 'mapped', 'validated', 'previewed',
  'confirmed', 'processing', 'processed', 'failed', 'cancelled', 'expired', 'reset'
));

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
  -- Taken back by a member. Its rows are marked as replaced in the same transaction, so they count nowhere.
  if old.state = 'processed' and new.state = 'reset'
     and (to_jsonb(new) - 'state') = (to_jsonb(old) - 'state') then
    new.updated_at := now();
    return new;
  end if;
  if old.state in ('processed', 'failed', 'cancelled', 'expired', 'reset') then
    raise exception 'Batch is final: %', old.state using errcode = 'check_violation';
  end if;

  -- Read again from the start: nothing of the first reading may stay.
  if old.state in ('identified', 'mapped', 'validated', 'previewed') and new.state = 'inspected' then
    if num_nonnulls(new.marketplace_account_id, new.report_type, new.currency, new.currency_found, new.currency_note,
                    new.member_currency, new.preview_fingerprint, new.confirmed_at, new.failure_code) > 0
       or new.currency_note_is_unread or new.member_choices <> '{}' or new.seller_refs <> '{}' then
      raise exception 'A batch that is read again starts empty' using errcode = 'check_violation';
    end if;
    new.updated_at := now();
    return new;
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

-- The cleanup of raw files treats a reset upload like every other one that has ended.
create or replace function app.expire_overdue_uploads() returns integer
  language sql security definer
  set search_path = pg_catalog
as $$
  with overdue as (
    select batch.id
    from app.upload_batches as batch
    where batch.state not in ('processed', 'failed', 'cancelled', 'expired', 'reset')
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
    and batch.state in ('processed', 'failed', 'cancelled', 'expired', 'reset')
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
    and batch.state in ('processed', 'failed', 'cancelled', 'expired', 'reset')
$$;

CREATE OR REPLACE FUNCTION app.guard_held_row_decision()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog'
AS $function$
declare
  line record;
begin
  -- Only clear_saved_history can do this. The decision that this one was copied from is deleted.
  if tg_op = 'UPDATE' and old.carried_from is not null and new.carried_from is null
     and (to_jsonb(new) - 'carried_from') = (to_jsonb(old) - 'carried_from') then
    return null;
  end if;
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
-- Forgetting where a decision came from changes nothing about the row.
drop trigger held_row_decisions_mark on app.held_row_decisions;
create trigger held_row_decisions_mark after insert or update of voided_at on app.held_row_decisions
  for each row execute function app.mark_held_row();

-- The only way in which the app can delete reports. The backend itself still has no right to delete anything.
-- The workspace is always the one of this transaction, and only its owner gets through. Expenses, product costs, the
-- marketplace accounts, remembered column matches and the audit log stay.
create function app.clear_saved_history(only_account uuid) returns integer
  language plpgsql security definer
  set search_path = pg_catalog
as $$
declare
  org constant uuid := nullif(current_setting('app.organization_id', true), '')::uuid;
  batches uuid[];
  files uuid[];
  statement_ids uuid[];
  rows_held uuid[];
begin
  if org is null or app.member_role() is distinct from 'owner' then
    raise exception 'Only an owner can clear the history' using errcode = 'insufficient_privilege';
  end if;
  if only_account is not null and not exists (
    select from app.marketplace_accounts where organization_id = org and id = only_account
  ) then
    raise exception 'This account is not in this workspace' using errcode = 'insufficient_privilege';
  end if;

  select coalesce(array_agg(id), '{}') into batches from (
    select id from app.upload_batches
    where organization_id = org and state in ('processed', 'failed', 'cancelled', 'expired', 'reset')
      and (only_account is null or marketplace_account_id = only_account)
    order by id for update
  ) as ended;
  if exists (
    select from app.upload_files
    where organization_id = org and upload_batch_id = any(batches) and raw_deleted_at is null
  ) then
    raise exception 'A raw file is still stored, and its row says where' using errcode = 'object_in_use';
  end if;
  select coalesce(array_agg(id), '{}') into files
    from app.upload_files where organization_id = org and upload_batch_id = any(batches);
  select coalesce(array_agg(id), '{}') into statement_ids
    from app.statements where organization_id = org and upload_batch_id = any(batches);
  select coalesce(array_agg(id), '{}') into rows_held
    from app.quarantined_lines where organization_id = org and upload_file_id = any(files);

  -- A report that moved to another account took its decisions along
  update app.held_row_decisions as later set carried_from = null
    from app.held_row_decisions as earlier
    where later.organization_id = org and earlier.organization_id = org and later.carried_from = earlier.id
      and earlier.quarantined_line_id = any(rows_held) and later.quarantined_line_id <> all(rows_held);
  delete from app.held_row_decisions where organization_id = org and quarantined_line_id = any(rows_held);
  delete from app.quarantined_lines where organization_id = org and id = any(rows_held);
  delete from app.payout_confirmations where organization_id = org and statement_id = any(statement_ids);
  delete from app.payouts where organization_id = org and statement_id = any(statement_ids);
  delete from app.statement_lines where organization_id = org and statement_id = any(statement_ids);
  delete from app.order_lines where organization_id = org and upload_file_id = any(files);
  delete from app.side_records where organization_id = org and upload_file_id = any(files);
  delete from app.statements where organization_id = org and id = any(statement_ids);
  delete from app.calculation_runs where organization_id = org and upload_batch_id = any(batches);
  delete from app.upload_files where organization_id = org and id = any(files);
  delete from app.upload_batches where organization_id = org and id = any(batches);
  return cardinality(batches);
end
$$;
revoke all on function app.clear_saved_history(uuid) from public;
grant execute on function app.clear_saved_history(uuid) to app_backend;
