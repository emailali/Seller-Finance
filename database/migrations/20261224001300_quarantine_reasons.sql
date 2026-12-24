-- Two more reasons for quarantine.
--   unreadable_reference   an order or statement number that is missing or has signs that a real one never has
--   amounts_do_not_add_up  a Noon row whose amounts do not give the total that the same row states
alter table app.quarantined_lines drop constraint quarantined_lines_reason_check;
alter table app.quarantined_lines add constraint quarantined_lines_reason_check check (reason in (
  'unknown_line_type', 'unreadable_amount', 'unreadable_date', 'unsupported_currency', 'vat_mismatch',
  'unreadable_reference', 'amounts_do_not_add_up'
));
