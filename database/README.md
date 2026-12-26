# Database

PostgreSQL 17 on Supabase. All tables are in the `app` schema. The design is in `docs/DATABASE_DESIGN.md`, and the
isolation rules are in `docs/SECURITY_THREAT_MODEL.md`.

| Path | Holds |
| --- | --- |
| `migrations/` | Forward migrations, applied in file-name order |
| `rollbacks/` | One `.down.sql` per migration. Kept apart so that no tool applies them by accident |
| `checks/verify_schema.sql` | 25 read-only checks of the finished schema |
| `migrate.sh` | Applies, rolls back and verifies. Needs `bash`, `psql` and `sha256sum` |

## Migrations

| File | Creates |
| --- | --- |
| `20261223000100_schema_and_roles` | `app` schema, `app_backend` role, money types, helpers |
| `20261223000200_tenancy` | `organizations`, `organization_members`, `marketplace_accounts` |
| `20261223000300_ingestion` | `upload_batches`, `upload_files`, `column_mappings` |
| `20261223000400_products_and_statements` | `products`, `product_listings`, `product_costs`, `statements`, `order_lines`, `statement_lines`, `payouts`, `payout_confirmations`, `quarantined_lines` |
| `20261223000500_expenses` | `expenses`, `expense_revisions`, `live_expenses` view |
| `20261223000600_calculations_and_audit` | `calculation_runs`, `audit_events` |
| `20261223000700_rls_and_grants` | Forced row-level security, policies, rights |
| `20261223000800_membership_in_tenant_policies` | Active membership check in the tenant policies (D13) |
| `20261223000900_sessions` | `sessions` and its policies |
| `20261223001000_member_management` | Creating organizations, managing members, and the three roles in the database |
| `20261224001100_mapping_fields_for_amazon` | Three more fields that a marketplace column may be mapped to |
| `20261224001200_mapping_fields_for_noon` | The fields that Noon's reports need |
| `20261224001300_quarantine_reasons` | Two more reasons for quarantine: an unreadable reference, and amounts that do not add up |
| `20261224001400_importing` | What saving an upload needs: the sheet number, the printed VAT of an order, and six more reasons for quarantine |
| `20261224001500_raw_file_cleanup` | Five functions with which the backend deletes overdue raw files of every organization, and nothing else |
| `20261224001600_lines_without_a_date` | Statement lines whose report states no date |
| `20261224001700_hardening` | Two more reasons for quarantine, six more mapping fields, and the currency that a member stated |
| `20261225001800_held_row_decisions` | Decisions about held rows by hand, and what a rebuild replaced |
| `20261225001900_order_lifecycle` | Refund logs, returns, schedules and tax invoices, which are in no payout |
| `20261225002000_payout_confirmations_by_number` | Bank confirmations that name an account and a payout number |
| `20261225002100_leads` | `outreach.leads`, outside of the tenant tables. The backend can add a lead and read none |
| `20261225002200_leads_can_be_sent_again` | A message whose email failed can be sent again |

## Apply

Use the owner connection (`postgres` on Supabase) as a direct or session connection, not the transaction pooler.

```bash
export MIGRATION_DATABASE_URL='postgresql://postgres:...@.../postgres'
./migrate.sh status
./migrate.sh up
./migrate.sh verify
```

Each file runs in one transaction together with its entry in `app_migrations.applied`, so a failed file leaves nothing
behind. The entry includes a SHA-256. **Never edit an applied file:** `up` stops if one changed. Add a new file, with
its own rollback.

Use only this script for these files. The Supabase CLI keeps a separate history and would apply them again.

Then, once per environment:

1. Give `app_backend` a password. The migration sets none, so no secret is in the repository. In `psql`, run
   `\password app_backend`. Store it only in the backend's `DATABASE_URL`.
2. In the Supabase dashboard, check that `app` is **not** in the exposed schemas of the Data API.

## Roll back

```bash
./migrate.sh down 1    # the last migration
./migrate.sh down 10   # everything, including the role
```

- A rollback drops tables, so it is for local and empty databases. It refuses to run once an organization exists.
- It is blocked when `APP_ENV=production`.
- Once there is data, write a new forward migration instead, and take a backup before you apply it.
- `app_backend` is shared by the whole cluster. Dropping it fails if another database there still uses it.

## Back up and restore

`./rehearse_restore.sh` takes a backup of `MIGRATION_DATABASE_URL`, restores it into a throwaway PostgreSQL and compares every table by count
and checksum. Then it checks the schema, and that a member of the copy sees their own organization only. It changes nothing at the source,
and deletes the backup at the end. The workflow **Gate S on staging** runs it on the hosted database.

For a real restore, into a new and empty project:

1. Create the role: run `migrations/20261223000100_schema_and_roles.sql`, then `drop schema app cascade`. A backup holds no roles.
2. `pg_restore --no-owner --exit-on-error --single-transaction` with a backup made by
   `pg_dump --format=custom --no-owner --schema=app --schema=app_migrations --schema=outreach`.
3. `./migrate.sh up`, `./migrate.sh verify`, and `psql -f checks/gate_s.sql`.
4. Give `app_backend` a new password, and put it in `DATABASE_URL` of the API.
5. Accounts and passwords live in Supabase's `auth` schema, which only Supabase's own backups hold. Restore those in the dashboard. The ids of
   the people must stay the same, because the members point to them.

Supabase makes [daily backups on paid plans](https://supabase.com/docs/guides/platform/backups) and none on the free one.

## Try it locally

```bash
docker run -d --name ledger-db -e POSTGRES_PASSWORD=local_only -p 127.0.0.1:54321:5432 supabase/postgres:17.6.1.063
export MIGRATION_DATABASE_URL='postgresql://postgres:local_only@127.0.0.1:54321/postgres'
./migrate.sh up && ./migrate.sh verify
```

## What the backend must do

The database cannot do these for it:

- **Take `app.user_id` from a validated session only.** The policies check that this user is an active member of
  `app.organization_id`, but they cannot know whether the user id itself is genuine.
- **Ignore removed members.** `organization_members` returns a user's removed memberships too. Filter on
  `removed_at is null`.
- **Give a clear answer about roles.** The database stops a viewer from writing and anyone but an owner from managing
  members, but only with a technical error or by changing no rows.
- **Set the context in every transaction** with `set_config(..., true)`. Expense writes fail without `app.user_id`.
- **Quantize money before saving.** PostgreSQL rounds extra decimals silently: `1.005` becomes `1.01` in an expense.
- **Update expenses with a version:** `set version = version + 1 ... where id = ... and version = <the one read>`. No
  updated row means that someone else changed it.
- **Read expenses from `app.live_expenses`** and leave `is_scheduled` rows out of every actual total.

`app_backend` creates an organization only through `app.create_organization(name)`, which makes the current user its owner.
