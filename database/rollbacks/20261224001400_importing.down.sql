-- Rolls back 20261224001400_importing.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

alter table app.statements drop column period_is_from_rows;
comment on column app.statement_lines.amount_inc_vat is null;
alter table app.order_lines drop column printed_vat, drop column price_includes_vat;

-- Dropping the column also drops the constraint that uses it.
alter table app.statement_lines drop column sheet_number;
alter table app.order_lines drop column sheet_number;
alter table app.quarantined_lines drop column sheet_number;
alter table app.statement_lines add unique (organization_id, upload_file_id, row_number, component);
alter table app.order_lines add unique (organization_id, upload_file_id, row_number);
alter table app.quarantined_lines add unique (organization_id, upload_file_id, row_number);

alter table app.quarantined_lines drop constraint quarantined_lines_reason_check;
alter table app.quarantined_lines add constraint quarantined_lines_reason_check check (reason in (
  'unknown_line_type', 'unreadable_amount', 'unreadable_date', 'unsupported_currency', 'vat_mismatch',
  'unreadable_reference', 'amounts_do_not_add_up'
));
