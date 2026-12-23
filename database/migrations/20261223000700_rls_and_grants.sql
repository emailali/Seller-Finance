-- Design 3: forced row-level security, then the smallest set of rights for app_backend.
-- Until this file runs, app_backend can reach nothing in the schema.

do $$
declare
  target text;
begin
  for target in select tablename from pg_tables where schemaname = 'app' loop
    execute format('alter table app.%I enable row level security', target);
    execute format('alter table app.%I force row level security', target);
  end loop;

  -- A missing or empty setting gives null, which matches no row.
  foreach target in array array[
    'marketplace_accounts', 'upload_batches', 'upload_files', 'column_mappings',
    'statements', 'statement_lines', 'order_lines', 'payouts', 'payout_confirmations', 'quarantined_lines',
    'products', 'product_listings', 'product_costs', 'expenses', 'expense_revisions',
    'calculation_runs', 'audit_events'
  ] loop
    execute format($policy$
      create policy tenant_isolation on app.%I for all to app_backend
        using (organization_id = (select nullif(current_setting('app.organization_id', true), '')::uuid))
        with check (organization_id = (select nullif(current_setting('app.organization_id', true), '')::uuid))
    $policy$, target);
  end loop;
end
$$;

-- Membership is read before an organization is chosen, so it depends on the user alone.
create policy own_memberships on app.organization_members for select to app_backend
  using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));

-- A user sees an organization only through their own active membership.
create policy member_organizations on app.organizations for select to app_backend
  using (exists (
    select from app.organization_members as member
    where member.organization_id = organizations.id
      and member.user_id = (select nullif(current_setting('app.user_id', true), '')::uuid)
      and member.removed_at is null
  ));

-- Nothing for anyone by default.
revoke all on all tables in schema app from public;
revoke all on all functions in schema app from public;
do $$
declare
  api_role text;
begin
  for api_role in
    select rolname from pg_roles where rolname in ('anon', 'authenticated', 'service_role', 'authenticator')
  loop
    execute format('revoke all on schema app from %I', api_role);
    execute format('revoke all on all tables in schema app from %I', api_role);
    execute format('revoke all on all functions in schema app from %I', api_role);
  end loop;
end
$$;

grant usage on schema app to app_backend;
grant execute on function
  app.uae_today(), app.request_user_id(), app.mapping_is_allowed(jsonb)
to app_backend;

-- Read only: the backend cannot create a tenant or make anyone a member.
grant select on app.organizations, app.organization_members to app_backend;

-- No table has DELETE or TRUNCATE. Updates are limited to the columns that may change.
grant select, insert on
  app.marketplace_accounts, app.upload_batches, app.upload_files, app.column_mappings,
  app.statements, app.statement_lines, app.order_lines, app.payouts, app.payout_confirmations, app.quarantined_lines,
  app.products, app.product_listings, app.product_costs, app.expenses, app.expense_revisions,
  app.calculation_runs, app.audit_events
to app_backend;
grant select on app.live_expenses to app_backend;

grant update (display_name, archived_at) on app.marketplace_accounts to app_backend;
grant update (
  marketplace_account_id, state, report_type, failure_code, preview_fingerprint,
  confirmed_at, confirmed_by, confirm_idempotency_key, confirm_request_hash
) on app.upload_batches to app_backend;
grant update (raw_deleted_at) on app.upload_files to app_backend;
grant update (superseded_at) on app.statements to app_backend;
grant update (superseded_at, product_listing_id) on app.order_lines to app_backend;
grant update (voided_at, voided_by) on app.payout_confirmations to app_backend;
grant update (resolution, resolved_rule_version, resolved_by, resolved_at) on app.quarantined_lines to app_backend;
grant update (sku, name, archived_at) on app.products to app_backend;
grant update (product_id) on app.product_listings to app_backend;
grant update (voided_at, voided_by) on app.product_costs to app_backend;
grant update (
  amount, vat_amount, description, expense_date, category, note, treatment, version, deleted_at
) on app.expenses to app_backend;
grant update (status, results, test_outcomes, finished_at) on app.calculation_runs to app_backend;
