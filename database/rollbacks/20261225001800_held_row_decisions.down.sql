-- Rolls back 20261225001800_held_row_decisions.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

drop trigger quarantined_lines_resolution_guard on app.quarantined_lines;
drop table app.held_row_decisions;
drop function app.guard_held_row_decision();
drop function app.mark_held_row();
drop function app.guard_held_row_resolution();

alter table app.quarantined_lines drop constraint quarantined_lines_reason_check;
alter table app.quarantined_lines add constraint quarantined_lines_reason_check check (reason in (
  'unknown_line_type', 'unreadable_amount', 'unreadable_date', 'unsupported_currency', 'vat_mismatch',
  'unreadable_reference', 'amounts_do_not_add_up', 'missing_sku', 'conflicting_signs', 'conflicting_columns',
  'conflicting_statement_facts', 'duplicate_payout', 'period_already_imported', 'other_marketplace', 'duplicate_row'
));
