-- Tables 16 and 17: expenses, expense_revisions.
-- Limits and allowed values match frontend/lib/types.ts and frontend/components/expenses/expense-form.tsx.

create table app.expenses (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  amount app.expense_amount not null,
  vat_amount app.expense_amount,
  currency char(3) not null default 'AED' check (currency = 'AED'),
  description text not null check (char_length(btrim(description)) >= 1 and char_length(description) <= 200),
  expense_date date not null,
  category text not null check (category in (
    'Rent', 'Salaries', 'Marketing', 'Packaging', 'Shipping outside marketplace',
    'Utilities', 'Software', 'Professional services', 'Other'
  )),
  note text not null default '' check (char_length(note) <= 500),
  treatment text not null check (treatment in ('operating', 'excluded_inventory')), -- no default: never guessed
  reversal_of uuid,
  idempotency_key text not null check (char_length(idempotency_key) between 8 and 200),
  request_hash app.sha256_hex not null,
  version integer not null default 1 check (version >= 1),
  created_at timestamptz not null default now(),
  created_by uuid not null,
  updated_at timestamptz not null default now(),
  updated_by uuid not null,
  deleted_at timestamptz,
  deleted_by uuid,
  unique (organization_id, id),
  unique (organization_id, idempotency_key), -- covers deleted rows too, so a late retry cannot create one again
  foreign key (organization_id, reversal_of)
    references app.expenses (organization_id, id) on delete restrict,
  foreign key (organization_id, created_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  foreign key (organization_id, updated_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  foreign key (organization_id, deleted_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  constraint expenses_amount_sign check (
    (reversal_of is null and amount > 0) or (reversal_of is not null and amount < 0)
  ),
  constraint expenses_vat_within_amount check (
    vat_amount is null
    or vat_amount = 0
    or (sign(vat_amount) = sign(amount) and abs(vat_amount) <= abs(amount))
  ),
  constraint expenses_delete_is_complete check (num_nonnulls(deleted_at, deleted_by) in (0, 2))
);
comment on column app.expenses.amount is 'The amount paid, including any VAT.';
comment on column app.expenses.vat_amount is
  'VAT inside the amount, as entered by a person. Empty means not known. Never inferred from a rate.';
comment on column app.expenses.expense_date is
  'Business date in the UAE. A future date is allowed and means scheduled. See app.live_expenses.';
create unique index expenses_one_live_reversal_idx
  on app.expenses (organization_id, reversal_of) where deleted_at is null and reversal_of is not null;
create index expenses_reversal_of_idx on app.expenses (organization_id, reversal_of);
create index expenses_live_date_idx on app.expenses (organization_id, expense_date) where deleted_at is null;
create index expenses_created_by_idx on app.expenses (organization_id, created_by);
create index expenses_updated_by_idx on app.expenses (organization_id, updated_by);
create index expenses_deleted_by_idx on app.expenses (organization_id, deleted_by);

-- The rules for editing, deleting, restoring and reversing. The actor always comes from app.user_id.
create function app.guard_expense() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
declare
  original app.expenses%rowtype;
  actor constant uuid := app.request_user_id();
  content_changed boolean;
begin
  if actor is null then
    raise exception 'app.user_id is not set' using errcode = 'insufficient_privilege';
  end if;

  if tg_op = 'INSERT' then
    if new.version <> 1 or new.deleted_at is not null then
      raise exception 'A new expense starts live at version 1' using errcode = 'check_violation';
    end if;
    new.created_by := actor;
    new.updated_by := actor;
    new.created_at := now();
    new.updated_at := now();
  else
    if new.version <> old.version + 1 then
      raise exception 'Expected version %', old.version + 1 using errcode = 'check_violation';
    end if;
    new.updated_by := actor;
    new.updated_at := now();
    content_changed := (
      new.amount, new.vat_amount, new.currency, new.description, new.expense_date, new.category, new.note, new.treatment
    ) is distinct from (
      old.amount, old.vat_amount, old.currency, old.description, old.expense_date, old.category, old.note, old.treatment
    );
    if new.id <> old.id or new.organization_id <> old.organization_id
       or new.reversal_of is distinct from old.reversal_of
       or new.idempotency_key <> old.idempotency_key or new.request_hash <> old.request_hash
       or new.created_at <> old.created_at or new.created_by <> old.created_by then
      raise exception 'This field of an expense cannot change' using errcode = 'check_violation';
    end if;
    if content_changed and (old.deleted_at is not null or new.deleted_at is not null) then
      raise exception 'A deleted expense cannot be edited' using errcode = 'check_violation';
    end if;
    if content_changed and old.reversal_of is not null then
      raise exception 'A reversal cannot be edited' using errcode = 'check_violation';
    end if;
    if new.deleted_at is null then
      new.deleted_by := null;
    elsif old.deleted_at is null then
      new.deleted_at := now();
      new.deleted_by := actor;
    else
      raise exception 'The expense is already deleted' using errcode = 'check_violation';
    end if;
    -- The row lock taken by this update makes a reversal in another transaction visible here.
    if exists (
      select from app.expenses as reversal
      where reversal.organization_id = old.organization_id
        and reversal.reversal_of = old.id and reversal.deleted_at is null
    ) then
      raise exception 'The expense has a live reversal' using errcode = 'check_violation';
    end if;
  end if;

  -- A new or restored reversal must cancel its original exactly.
  if new.reversal_of is not null and new.deleted_at is null then
    select * into original from app.expenses
      where organization_id = new.organization_id and id = new.reversal_of
      for update;
    if not found or original.deleted_at is not null then
      raise exception 'The original expense does not exist or is deleted' using errcode = 'foreign_key_violation';
    end if;
    if original.reversal_of is not null then
      raise exception 'A reversal cannot be reversed' using errcode = 'check_violation';
    end if;
    if (new.amount, new.vat_amount, new.category, new.treatment, new.currency)
       is distinct from (-original.amount, -original.vat_amount, original.category, original.treatment, original.currency) then
      raise exception 'A reversal must negate the original' using errcode = 'check_violation';
    end if;
    if original.expense_date > app.uae_today() and new.expense_date <> original.expense_date then
      raise exception 'The reversal of a scheduled expense takes its date' using errcode = 'check_violation';
    end if;
  end if;
  return new;
end
$$;
create trigger expenses_guard before insert or update on app.expenses
  for each row execute function app.guard_expense();

create table app.expense_revisions (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  expense_id uuid not null,
  version integer not null check (version >= 1),
  action text not null check (action in ('created', 'reversal_created', 'updated', 'deleted', 'restored')),
  snapshot jsonb not null check (jsonb_typeof(snapshot) = 'object'),
  actor_id uuid not null,
  created_at timestamptz not null default now(),
  unique (organization_id, id),
  unique (organization_id, expense_id, version),
  foreign key (organization_id, expense_id)
    references app.expenses (organization_id, id) on delete restrict,
  foreign key (organization_id, actor_id)
    references app.organization_members (organization_id, user_id) on delete restrict
);
create index expense_revisions_actor_idx on app.expense_revisions (organization_id, actor_id);
create trigger expense_revisions_append_only before update or delete on app.expense_revisions
  for each row execute function app.refuse_change();
create trigger expense_revisions_no_truncate before truncate on app.expense_revisions
  for each statement execute function app.refuse_change();

-- One revision for every version, in the same transaction. Amounts are strings, never JSON numbers.
create function app.record_expense_revision() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
begin
  insert into app.expense_revisions (organization_id, expense_id, version, action, snapshot, actor_id)
  values (
    new.organization_id, new.id, new.version,
    case
      when tg_op = 'INSERT' and new.reversal_of is not null then 'reversal_created'
      when tg_op = 'INSERT' then 'created'
      when old.deleted_at is null and new.deleted_at is not null then 'deleted'
      when old.deleted_at is not null and new.deleted_at is null then 'restored'
      else 'updated'
    end,
    jsonb_build_object(
      'amount', new.amount::text, 'vat_amount', new.vat_amount::text, 'currency', new.currency,
      'description', new.description, 'expense_date', new.expense_date, 'category', new.category,
      'note', new.note, 'treatment', new.treatment, 'reversal_of', new.reversal_of, 'deleted_at', new.deleted_at
    ),
    new.updated_by
  );
  return null;
end
$$;
create trigger expenses_record_revision after insert or update on app.expenses
  for each row execute function app.record_expense_revision();

-- is_scheduled is worked out on every read, so it changes at midnight in the UAE without a job.
-- security_invoker keeps row-level security working for whoever queries the view.
create view app.live_expenses with (security_invoker = true, security_barrier = true) as
  select expenses.*, expenses.expense_date > app.uae_today() as is_scheduled
  from app.expenses
  where expenses.deleted_at is null;
comment on view app.live_expenses is
  'Expenses that are not deleted. Leave out is_scheduled rows in every actual total, including totals over all dates.';
