-- Which saved orders and remembered column matches come from before D37, when the price of one unit could be taken as
-- the amount. Shows no names or order numbers, because the result ends up in a log.
\pset footer off
begin read only;
\echo Saved orders by organization and account
select dense_rank() over (order by o.organization_id) as organization,
       dense_rank() over (order by o.marketplace_account_id) as account, a.marketplace, o.created_at::date as saved_on,
       o.superseded_at is not null as replaced, count(*) as rows, sum(o.quantity) as units,
       sum(o.amount_inc_vat) as amount, sum(o.discount_amount) as discount
from app.order_lines o
join app.marketplace_accounts a on a.id = o.marketplace_account_id
group by o.organization_id, o.marketplace_account_id, 3, 4, 5 order by 1, 2, 4;
\echo Order numbers that more than one organization saved by itself
select count(*) as order_numbers, max(organizations) as organizations from (
  select count(distinct organization_id) as organizations from app.order_lines group by order_ref
  having count(distinct organization_id) > 1) shared;
\echo Order rows whose account belongs to another organization (must be 0)
select count(*) as misplaced from app.order_lines o join app.marketplace_accounts a on a.id = o.marketplace_account_id
where a.organization_id <> o.organization_id;
\echo Column matches made by hand for orders
select dense_rank() over (order by organization_id) as organization, report_type, version, created_at::date as made_on, positions
from app.column_mappings where report_type in ('noon_orders', 'amazon_ae_all_orders') and positions is not null order by 1, 2;
rollback;
