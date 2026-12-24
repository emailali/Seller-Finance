-- What Process (Day 16) needs to save a report.

-- More reasons to hold a row for review:
--   missing_sku                  an order without a usable product code
--   conflicting_signs            a row that only adds up with the opposite sign of the other rows
--   conflicting_columns          two columns for one thing with different values, such as a fee with and without VAT
--   conflicting_statement_facts  a settlement that gives its period or total in two ways
--   duplicate_payout             a payout number that appears twice
--   period_already_imported      a new row on the last day of an earlier export
alter table app.quarantined_lines drop constraint quarantined_lines_reason_check;
alter table app.quarantined_lines add constraint quarantined_lines_reason_check check (reason in (
  'unknown_line_type', 'unreadable_amount', 'unreadable_date', 'unsupported_currency', 'vat_mismatch',
  'unreadable_reference', 'amounts_do_not_add_up', 'missing_sku', 'conflicting_signs', 'conflicting_columns',
  'conflicting_statement_facts', 'duplicate_payout', 'period_already_imported'
));

-- A workbook can hold the same report on several sheets, so a row number alone does not name a row.
alter table app.statement_lines add column sheet_number smallint not null default 1 check (sheet_number >= 1);
alter table app.order_lines add column sheet_number smallint not null default 1 check (sheet_number >= 1);
alter table app.quarantined_lines add column sheet_number smallint not null default 1 check (sheet_number >= 1);
do $$
declare
  target record;
begin
  for target in
    select conrelid::regclass as in_table, conname from pg_constraint
    where contype = 'u' and pg_get_constraintdef(oid) in (
      'UNIQUE (organization_id, upload_file_id, row_number)',
      'UNIQUE (organization_id, upload_file_id, row_number, component)'
    )
  loop
    execute format('alter table %s drop constraint %I', target.in_table, target.conname);
  end loop;
end
$$;
alter table app.statement_lines add constraint statement_lines_place_key
  unique (organization_id, upload_file_id, sheet_number, row_number, component);
alter table app.order_lines add constraint order_lines_place_key
  unique (organization_id, upload_file_id, sheet_number, row_number);
alter table app.quarantined_lines add constraint quarantined_lines_place_key
  unique (organization_id, upload_file_id, sheet_number, row_number);

-- Nobody has confirmed yet whether these printed amounts include VAT, so the database must not claim it.
alter table app.order_lines add column price_includes_vat boolean;
alter table app.order_lines add column printed_vat app.statement_amount;
comment on column app.order_lines.price_includes_vat is
  'Empty means unknown. Then amount_inc_vat holds the price as printed, and says nothing about VAT.';
comment on column app.order_lines.printed_vat is 'The VAT that the report prints next to the price.';
comment on column app.statement_lines.amount_inc_vat is
  'With vat_treatment unknown, the amount as printed. It then says nothing about VAT.';

alter table app.statements add column period_is_from_rows boolean not null default false;
comment on column app.statements.period_is_from_rows is
  'True if the report does not state its period clearly. The period is then the first and last date of its rows.';
