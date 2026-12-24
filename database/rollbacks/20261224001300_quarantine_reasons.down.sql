-- Rolls back 20261224001300_quarantine_reasons.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

alter table app.quarantined_lines drop constraint quarantined_lines_reason_check;
alter table app.quarantined_lines add constraint quarantined_lines_reason_check check (reason in (
  'unknown_line_type', 'unreadable_amount', 'unreadable_date', 'unsupported_currency', 'vat_mismatch'
));
