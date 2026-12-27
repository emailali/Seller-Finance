-- Rolls back 20261227002300_organization_names.sql. Names that were changed stay.
revoke update (name) on app.organizations from app_backend;
drop policy owner_renames on app.organizations;
