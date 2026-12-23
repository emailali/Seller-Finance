-- Rolls back 20261223000100_schema_and_roles.sql.
-- drop schema has no cascade, so this fails if any table is left.
drop function app.refuse_change();
drop function app.request_user_id();
drop function app.uae_today();
drop domain app.sha256_hex;
drop domain app.marketplace_ref;
drop domain app.expense_amount;
drop domain app.statement_amount;
drop schema app;
-- Roles are shared by the whole cluster. This fails if app_backend still has rights somewhere.
drop role app_backend;
