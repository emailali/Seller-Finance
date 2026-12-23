-- Tables 4 to 6: upload_batches, upload_files, column_mappings.

create table app.upload_batches (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  marketplace_account_id uuid,
  source_type text not null default 'file' check (source_type = 'file'),
  state text not null default 'uploaded' check (state in (
    'uploaded', 'inspected', 'identified', 'mapped', 'validated', 'previewed',
    'confirmed', 'processing', 'processed', 'failed', 'cancelled', 'expired'
  )),
  report_type text check (report_type ~ '^[a-z0-9_]{1,64}$'),
  failure_code text check (failure_code ~ '^[a-z0-9_]{1,64}$'),
  preview_fingerprint app.sha256_hex,
  confirmed_at timestamptz,
  confirmed_by uuid,
  confirm_idempotency_key text check (char_length(confirm_idempotency_key) between 8 and 200),
  confirm_request_hash app.sha256_hex,
  created_by uuid not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (organization_id, id),
  foreign key (organization_id, marketplace_account_id)
    references app.marketplace_accounts (organization_id, id) on delete restrict,
  foreign key (organization_id, created_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  foreign key (organization_id, confirmed_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  constraint upload_batches_identified_has_account check (
    marketplace_account_id is not null
    or state in ('uploaded', 'inspected', 'failed', 'cancelled', 'expired')
  ),
  constraint upload_batches_preview_has_fingerprint check (
    preview_fingerprint is not null
    or state not in ('previewed', 'confirmed', 'processing', 'processed')
  ),
  constraint upload_batches_confirm_is_complete check (
    num_nonnulls(confirmed_at, confirmed_by, confirm_idempotency_key, confirm_request_hash) in (0, 4)
  ),
  constraint upload_batches_processing_needs_confirm check (
    confirmed_at is not null or state not in ('confirmed', 'processing', 'processed')
  )
);
create unique index upload_batches_confirm_key_idx
  on app.upload_batches (organization_id, confirm_idempotency_key);
create index upload_batches_account_idx on app.upload_batches (organization_id, marketplace_account_id);
create index upload_batches_created_by_idx on app.upload_batches (organization_id, created_by);
create index upload_batches_confirmed_by_idx on app.upload_batches (organization_id, confirmed_by);

-- One step forward at a time, or out to an end state. An end state is final.
create function app.guard_upload_batch() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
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

  new.updated_at := now();
  return new;
end
$$;
create trigger upload_batches_guard before insert or update on app.upload_batches
  for each row execute function app.guard_upload_batch();

-- Metadata only. The original file name is left out on purpose: it can hold a person's name.
create table app.upload_files (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  upload_batch_id uuid not null,
  sha256 app.sha256_hex not null,
  size_bytes bigint not null check (size_bytes between 1 and 20971520), -- 20 MB
  file_type text not null check (file_type in ('csv', 'xlsx')),
  storage_key text not null check (storage_key ~ '^[A-Za-z0-9/_-]{16,200}$'),
  created_at timestamptz not null default now(),
  raw_expires_at timestamptz not null default now() + interval '24 hours',
  raw_deleted_at timestamptz,
  unique (organization_id, id),
  unique (storage_key),
  foreign key (organization_id, upload_batch_id)
    references app.upload_batches (organization_id, id) on delete restrict,
  constraint upload_files_ttl_24h check (
    raw_expires_at > created_at and raw_expires_at <= created_at + interval '24 hours'
  )
);
comment on column app.upload_files.raw_deleted_at is
  'Set only after storage confirms the deletion. Empty means the raw file must be assumed to exist.';
create index upload_files_batch_idx on app.upload_files (organization_id, upload_batch_id);
create index upload_files_sha256_idx on app.upload_files (organization_id, sha256);
create index upload_files_overdue_idx on app.upload_files (raw_expires_at) where raw_deleted_at is null;

create function app.guard_upload_file() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
begin
  if old.raw_deleted_at is not null and new.raw_deleted_at is distinct from old.raw_deleted_at then
    raise exception 'raw_deleted_at is set once' using errcode = 'check_violation';
  end if;
  return new;
end
$$;
create trigger upload_files_guard before update on app.upload_files
  for each row execute function app.guard_upload_file();

-- The only fields a marketplace column may be mapped to. There is no field for buyer data.
create function app.mapping_is_allowed(mapping jsonb) returns boolean
  language sql immutable
  set search_path = pg_catalog
as $$
  select jsonb_typeof(mapping) = 'object'
    and mapping <> '{}'::jsonb
    and not exists (
      select from jsonb_each(case when jsonb_typeof(mapping) = 'object' then mapping else '{}'::jsonb end) as pair
      where jsonb_typeof(pair.value) <> 'string'
        or pair.value #>> '{}' not in (
          'statement_ref', 'payout_ref', 'order_ref', 'marketplace_sku', 'quantity', 'line_type', 'fee_name',
          'posted_at', 'posted_on', 'period_start', 'period_end', 'currency',
          'amount_ex_vat', 'vat_amount', 'amount_inc_vat', 'vat_rate',
          'opening_balance', 'closing_balance', 'stated_total', 'payout_amount', 'paid_on'
        )
    )
$$;

create table app.column_mappings (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  marketplace_account_id uuid not null,
  report_type text not null check (report_type ~ '^[a-z0-9_]{1,64}$'),
  version integer not null check (version >= 1),
  header_fingerprint app.sha256_hex not null,
  mapping jsonb not null,
  confirmed_by uuid not null,
  created_at timestamptz not null default now(),
  unique (organization_id, id),
  unique (organization_id, marketplace_account_id, report_type, version),
  foreign key (organization_id, marketplace_account_id)
    references app.marketplace_accounts (organization_id, id) on delete restrict,
  foreign key (organization_id, confirmed_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  constraint column_mappings_allowlist check (app.mapping_is_allowed(mapping))
);
comment on column app.column_mappings.mapping is 'File header to allowlisted field. Headers that are not mapped are dropped.';
create index column_mappings_confirmed_by_idx on app.column_mappings (organization_id, confirmed_by);
