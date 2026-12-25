-- What a member decided about rows that were held for review (Day 22).
--
-- A decision never changes the row that was read. It is a record of its own, it can be taken back, and it is never
-- deleted. When a newer import replaces a statement, the decisions that still hold are copied to the new rows with
-- carried_from, so the earlier state stays as it was.
create table app.held_row_decisions (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  quarantined_line_id uuid not null,
  -- classification: the amount is the one that was read. adjustment: a member typed the amount.
  kind text not null check (kind in ('classification', 'adjustment')),
  classification text not null check (classification in (
    'sale', 'vat_on_sales', 'commission', 'fulfilment', 'storage', 'advertising', 'other_fees', 'vat_on_fees',
    'vat_withheld', 'refunds', 'rebates', 'penalties', 'adjustments', 'shipping_credits', 'reimbursements',
    'reserve_held', 'reserve_released', 'left_out'
  )),
  amount app.statement_amount not null,
  decided_by uuid not null,
  decided_at timestamptz not null default now(),
  carried_from uuid,
  created_at timestamptz not null default now(),
  voided_at timestamptz,
  voided_by uuid,
  unique (organization_id, id),
  foreign key (organization_id, quarantined_line_id)
    references app.quarantined_lines (organization_id, id) on delete restrict,
  foreign key (organization_id, decided_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  foreign key (organization_id, voided_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  foreign key (organization_id, carried_from)
    references app.held_row_decisions (organization_id, id) on delete restrict,
  constraint held_row_decisions_void_is_complete check ((voided_at is null) = (voided_by is null)),
  constraint held_row_decisions_adjustment_counts check (
    kind = 'classification' or (amount <> 0 and classification <> 'left_out')
  )
);
create index held_row_decisions_line_idx on app.held_row_decisions (organization_id, quarantined_line_id);
create index held_row_decisions_decided_by_idx on app.held_row_decisions (organization_id, decided_by);
create index held_row_decisions_voided_by_idx on app.held_row_decisions (organization_id, voided_by);
create index held_row_decisions_carried_from_idx on app.held_row_decisions (organization_id, carried_from);
create unique index held_row_decisions_one_live_idx on app.held_row_decisions (organization_id, quarantined_line_id)
  where voided_at is null;

-- member_decision: the app can read this row now, but a member chose to keep an earlier decision about it.
alter table app.quarantined_lines drop constraint quarantined_lines_reason_check;
alter table app.quarantined_lines add constraint quarantined_lines_reason_check check (reason in (
  'unknown_line_type', 'unreadable_amount', 'unreadable_date', 'unsupported_currency', 'vat_mismatch',
  'unreadable_reference', 'amounts_do_not_add_up', 'missing_sku', 'conflicting_signs', 'conflicting_columns',
  'conflicting_statement_facts', 'duplicate_payout', 'period_already_imported', 'other_marketplace', 'duplicate_row',
  'member_decision'
));

create function app.guard_held_row_decision() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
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
  select held.amount, held.reason, held.currency_text, statement.superseded_at, batch.report_type into line
    from app.quarantined_lines held
    join app.statements statement
      on statement.organization_id = held.organization_id and statement.id = held.statement_id
    join app.upload_batches batch
      on batch.organization_id = statement.organization_id and batch.id = statement.upload_batch_id
    where held.organization_id = new.organization_id and held.id = new.quarantined_line_id;
  if not found then
    raise exception 'This held row belongs to no statement' using errcode = 'check_violation';
  end if;
  if line.superseded_at is not null then
    raise exception 'The statement of this held row was replaced' using errcode = 'check_violation';
  end if;
  if tg_op = 'UPDATE' then
    return null;
  end if;
  if line.report_type = 'noon_payout_summary' then
    raise exception 'A list of payouts has no lines to classify' using errcode = 'check_violation';
  end if;
  if new.kind = 'classification' then
    if line.amount is null or line.reason = 'unsupported_currency' then
      raise exception 'Without an amount that was read in AED, a row needs a manual adjustment'
        using errcode = 'check_violation';
    end if;
    if new.amount <> line.amount then
      raise exception 'A classification keeps the amount that was read' using errcode = 'check_violation';
    end if;
  elsif new.carried_from is null and line.amount is not null then
    raise exception 'The amount of this row was read, so it cannot be typed' using errcode = 'check_violation';
  end if;
  if new.carried_from is null and (new.classification = 'left_out') and line.reason not in (
    'duplicate_payout', 'period_already_imported', 'other_marketplace', 'duplicate_row'
  ) then
    raise exception 'Only a double row, or one of another marketplace, can be left out'
      using errcode = 'check_violation';
  end if;
  if line.reason = 'other_marketplace' and new.classification <> 'left_out' then
    raise exception 'A row of another marketplace cannot count for this account' using errcode = 'check_violation';
  end if;
  return null;
end
$$;
-- After an insert, so that row-level security has the first word. Triggers run in the order of their names.
create trigger held_row_decisions_guard after insert or update on app.held_row_decisions
  for each row execute function app.guard_held_row_decision();

-- Keeps the held row in step, so that "resolution is null" stays the one test for a row that still waits.
create function app.mark_held_row() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
begin
  if new.voided_at is null then
    update app.quarantined_lines
      set resolution = 'member', resolved_by = new.decided_by, resolved_at = new.decided_at
      where organization_id = new.organization_id and id = new.quarantined_line_id;
  else
    update app.quarantined_lines set resolution = null, resolved_by = null, resolved_at = null
      where organization_id = new.organization_id and id = new.quarantined_line_id;
  end if;
  return null;
end
$$;
create trigger held_row_decisions_mark after insert or update on app.held_row_decisions
  for each row execute function app.mark_held_row();

-- Nothing can call a row resolved without a decision that says what it is. Checked when the transaction ends.
create function app.guard_held_row_resolution() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
begin
  if exists (
    select from app.quarantined_lines held
    where held.organization_id = new.organization_id and held.id = new.id
      and coalesce(held.resolution = 'member', false) <> exists (
        select from app.held_row_decisions decision
        where decision.organization_id = held.organization_id and decision.quarantined_line_id = held.id
          and decision.voided_at is null
      )
  ) then
    raise exception 'A held row is resolved by a decision, and only by one' using errcode = 'check_violation';
  end if;
  return null;
end
$$;
create constraint trigger quarantined_lines_resolution_guard after insert or update on app.quarantined_lines
  deferrable initially deferred for each row execute function app.guard_held_row_resolution();

alter table app.held_row_decisions enable row level security;
alter table app.held_row_decisions force row level security;
create policy tenant_isolation on app.held_row_decisions for all to app_backend
  using (
    organization_id = (
      select member.organization_id
      from app.organization_members as member
      where member.organization_id = nullif(current_setting('app.organization_id', true), '')::uuid
        and member.user_id = nullif(current_setting('app.user_id', true), '')::uuid
        and member.removed_at is null
    )
  )
  with check (
    organization_id = (
      select member.organization_id
      from app.organization_members as member
      where member.organization_id = nullif(current_setting('app.organization_id', true), '')::uuid
        and member.user_id = nullif(current_setting('app.user_id', true), '')::uuid
        and member.removed_at is null
    )
  );
create policy viewer_cannot_insert on app.held_row_decisions as restrictive for insert to app_backend
  with check ((select app.member_role()) in ('owner', 'accountant'));
create policy viewer_cannot_update on app.held_row_decisions as restrictive for update to app_backend
  using (true)
  with check ((select app.member_role()) in ('owner', 'accountant'));

revoke all on app.held_row_decisions from public;
revoke all on function
  app.guard_held_row_decision(), app.mark_held_row(), app.guard_held_row_resolution()
from public;
do $$
declare
  api_role text;
begin
  for api_role in
    select rolname from pg_roles where rolname in ('anon', 'authenticated', 'service_role', 'authenticator')
  loop
    execute format('revoke all on app.held_row_decisions from %I', api_role);
    execute format(
      'revoke all on function app.guard_held_row_decision(), app.mark_held_row(), app.guard_held_row_resolution() from %I',
      api_role
    );
  end loop;
end
$$;
grant select, insert on app.held_row_decisions to app_backend;
grant update (voided_at, voided_by) on app.held_row_decisions to app_backend;
