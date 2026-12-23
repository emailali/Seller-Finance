-- D13: a tenant row is visible only to an active member of the organization.
-- Before this, the policies trusted app.organization_id, so a wrong id set by the backend exposed that tenant.

-- The subquery gives the chosen organization, or null when the user is not an active member of it. It does not depend
-- on the row, so it runs once per statement. nullif is needed because a setting that was local to an earlier
-- transaction reads as an empty string on a pooled connection, and an empty string is not a uuid.
do $$
declare
  target text;
  member_organization constant text := $expression$
    organization_id = (
      select member.organization_id
      from app.organization_members as member
      where member.organization_id = nullif(current_setting('app.organization_id', true), '')::uuid
        and member.user_id = nullif(current_setting('app.user_id', true), '')::uuid
        and member.removed_at is null
    )
  $expression$;
begin
  foreach target in array array[
    'marketplace_accounts', 'upload_batches', 'upload_files', 'column_mappings',
    'statements', 'statement_lines', 'order_lines', 'payouts', 'payout_confirmations', 'quarantined_lines',
    'products', 'product_listings', 'product_costs', 'expenses', 'expense_revisions',
    'calculation_runs', 'audit_events'
  ] loop
    execute format(
      'alter policy tenant_isolation on app.%I using (%s) with check (%s)',
      target, member_organization, member_organization
    );
  end loop;
end
$$;
