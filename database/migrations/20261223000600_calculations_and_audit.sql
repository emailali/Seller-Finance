-- Tables 18 and 19: calculation_runs, audit_events.

-- One Rebuild. A finished run is never changed. A new rebuild adds a new run.
create table app.calculation_runs (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  upload_batch_id uuid, -- the batch that caused the run, if one did
  engine_version text not null check (char_length(engine_version) between 1 and 64),
  rules_version text not null check (char_length(rules_version) between 1 and 64),
  status text not null default 'running' check (status in ('running', 'succeeded', 'failed')),
  inputs jsonb not null default '{}'::jsonb check (jsonb_typeof(inputs) = 'object'),
  results jsonb check (jsonb_typeof(results) = 'object'),
  test_outcomes jsonb check (jsonb_typeof(test_outcomes) = 'object'),
  started_by uuid,
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  unique (organization_id, id),
  foreign key (organization_id, upload_batch_id)
    references app.upload_batches (organization_id, id) on delete restrict,
  foreign key (organization_id, started_by)
    references app.organization_members (organization_id, user_id) on delete restrict,
  constraint calculation_runs_finish check ((status = 'running') = (finished_at is null)),
  constraint calculation_runs_success_has_results check (
    status <> 'succeeded' or (results is not null and test_outcomes is not null)
  ),
  -- A JSON number can become a float in a reader, so results hold strings only.
  constraint calculation_runs_results_have_no_json_numbers check (
    not jsonb_path_exists(results, 'strict $.** ? (@.type() == "number")')
  )
);
create index calculation_runs_batch_idx on app.calculation_runs (organization_id, upload_batch_id);
create index calculation_runs_started_by_idx on app.calculation_runs (organization_id, started_by);
create index calculation_runs_latest_idx on app.calculation_runs (organization_id, started_at desc);

create function app.guard_calculation_run() returns trigger
  language plpgsql
  set search_path = pg_catalog
as $$
begin
  if old.status <> 'running' then
    raise exception 'A finished calculation run cannot change' using errcode = 'check_violation';
  end if;
  return new;
end
$$;
create trigger calculation_runs_guard before update on app.calculation_runs
  for each row execute function app.guard_calculation_run();

create table app.audit_events (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references app.organizations (id) on delete restrict,
  actor_id uuid, -- empty for a background job
  event_type text not null check (event_type ~ '^[a-z0-9_.]{1,64}$'),
  entity_type text check (entity_type ~ '^[a-z0-9_]{1,64}$'),
  entity_id uuid,
  details jsonb not null default '{}'::jsonb check (jsonb_typeof(details) = 'object'),
  created_at timestamptz not null default now(),
  unique (organization_id, id),
  foreign key (organization_id, actor_id)
    references app.organization_members (organization_id, user_id) on delete restrict
);
comment on column app.audit_events.details is 'Ids and codes only. Never cell values, request bodies or buyer data.';
create index audit_events_actor_idx on app.audit_events (organization_id, actor_id);
create index audit_events_time_idx on app.audit_events (organization_id, created_at desc);
create trigger audit_events_append_only before update or delete on app.audit_events
  for each row execute function app.refuse_change();
create trigger audit_events_no_truncate before truncate on app.audit_events
  for each statement execute function app.refuse_change();
