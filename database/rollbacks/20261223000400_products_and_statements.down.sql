-- Rolls back 20261223000400_products_and_statements.sql. Refuses to run once any organization exists.
-- Makes the check below fail, not pass, if row-level security would hide rows from this role.
set local row_security = off;
do $$
begin
  if exists (select from app.organizations) then
    raise exception 'Refusing to roll back: app.organizations has data. Write a forward migration instead.';
  end if;
end
$$;

drop table app.quarantined_lines;
drop table app.payout_confirmations;
drop table app.payouts;
drop table app.statement_lines;
drop table app.order_lines;
drop table app.statements;
drop table app.product_costs;
drop table app.product_listings;
drop table app.products;
