# Database design

Approved on 2026-12-23 (D1) and built in `database/migrations/`. The 20th table, `sessions`,
was approved the same day (D18). To apply or roll back, see `database/README.md`.

## Rules for every table

1. **Tenant key.** Every table except `organizations` and `sessions` has `organization_id uuid not null`. A session belongs
   to a user, so its organization is empty until one is chosen.
2. **Composite foreign keys.** Every parent has `unique (organization_id, id)`. A child refers to
   `(organization_id, parent_id)`, so a row can never point into another organization.
3. **Row-level security** is enabled and forced on every table. See `SECURITY_THREAT_MODEL.md`.
4. **Money** is `numeric`, never `real`, `double precision` or `money`. Statement amounts keep the scale in the
   file: `numeric(18,4)`. Expense amounts are `numeric(14,2)`, which fits the frontend's 12-digit limit.
5. **Currency** is `char(3)`, an ISO 4217 code. `upload_batches.currency` is the only place that says it for a report and all its rows (D46).
6. **Times** are `timestamptz`. Business dates are `date` in UAE time.
7. **Schema.** Tables live in a schema that the Supabase Data API does not expose: `app`.
8. **Deletes** are restricted, not cascaded, so financial history cannot disappear with a parent row.

```sql
-- The pattern, for illustration
unique (organization_id, id),
foreign key (organization_id, upload_batch_id)
  references app.upload_batches (organization_id, id) on delete restrict
```

If the child column is null, PostgreSQL skips the check. So optional links are allowed, but a link that is set
must stay inside the organization.

## The 22 tables

| # | Table | Purpose | Main links |
| --- | --- | --- | --- |
| 1 | `organizations` | The tenant. Its own `id` is the tenant key | |
| 2 | `organization_members` | Who belongs, with a role | organizations |
| 3 | `marketplace_accounts` | One Amazon.ae or Noon seller account | organizations |
| 4 | `upload_batches` | One pass through the pipeline: state, `source_type`, preview fingerprint | marketplace_accounts |
| 5 | `upload_files` | File metadata: SHA-256, size, type, `raw_deleted_at`. Never the content | upload_batches |
| 6 | `column_mappings` | Confirmed header mappings, by version | marketplace_accounts |
| 7 | `statements` | One statement: period, opening and closing balance, stated total | marketplace_accounts, upload_batches |
| 8 | `statement_lines` | Every classified money movement: sale, fee, refund, VAT, reserve, adjustment | statements, order_lines |
| 9 | `order_lines` | Minimized sales lines: order reference, SKU, quantity, ex-VAT amount, VAT | marketplace_accounts, product_listings |
| 10 | `payouts` | Amounts the marketplace says it paid | statements |
| 11 | `payout_confirmations` | Bank receipt entered by a member (Enrich) | payouts |
| 12 | `quarantined_lines` | Lines that were not understood: reason, allowlisted fields only | upload_files, statements |
| 13 | `products` | The seller's own SKU | |
| 14 | `product_listings` | An Amazon.ae or Noon listing joined to a product | products, marketplace_accounts |
| 15 | `product_costs` | COGS per product with effective dates (Enrich) | products |
| 16 | `expenses` | Off-platform expenses | expenses (reversal) |
| 17 | `expense_revisions` | Edit history, append-only | expenses |
| 18 | `calculation_runs` | One Rebuild: engine version, inputs, results, test outcomes | upload_batches |
| 19 | `audit_events` | Security events: sign-in, export, delete, role change | organization_members |
| 20 | `sessions` | Signed-in browsers: hashed token, user, chosen organization, expiry, end | organization_members |
| 21 | `held_row_decisions` | What a member decided about a held row, and who took it back (Day 22) | quarantined_lines, organization_members |
| 22 | `side_records` | Rows of lists next to the statements: returns, refunds, adjustments, reimbursements, reserves, planned payouts, tax invoices for fees, bank deposits, and the totals and balances of a statement of account | marketplace_accounts, upload_files |

Advisor flags are computed from these tables and not stored. Fee-type rules live in versioned backend code, so a
calculation run can name the exact rules it used.

`outreach.leads` is apart from these. It holds the messages of the interest form, belongs to no organization, and `app_backend` can only
add to it, through `outreach.save_lead`. Never put `outreach` on the list of schemas that the Data API serves.

## `sessions`

| Column | Rule |
| --- | --- |
| `user_id` | The signed-in user. A session is created only for `app.user_id` |
| `organization_id` | The organization the person works in. Empty, or one where they are an active member |
| `token_hash` | Keyed hash of the cookie. Unique. The raw value is never stored |
| `csrf_token_hash` | Hash of the CSRF token of this session |
| `created_at`, `expires_at` | At most 7 days apart. The backend uses 12 hours |
| `revoked_at` | Set once, by sign-out or by the removal of the member. An ended session cannot change |

A session is read before the user is known. So the backend presents the hash of the cookie as `app.session_token_hash`,
and the policy shows only the matching row. The table cannot be listed. Old rows are kept until a clean-up job exists.

## Members and roles

- `app.create_organization(name)` creates an organization with the current user as its owner. The backend has no other way
  to create one.
- Only an owner can add, change or remove a member. Every active member can see the others.
- Removal sets `removed_at` and ends the person's sessions in that organization in the same transaction.
- An organization always keeps an active owner, even when two owners remove each other at the same moment.
- A viewer cannot insert or update, whatever the backend does. `audit_events` is the one exception, so that a viewer's
  sign-in is recorded.

## `expenses`

Field names and limits follow `frontend/lib/types.ts` and `expense-form.tsx`.

| Column | Rule |
| --- | --- |
| `id`, `organization_id` | UUIDs |
| `amount` | `numeric(14,2)`. The amount paid, including VAT. Above zero for a normal entry, below zero for a reversal |
| `vat_amount` | `numeric(14,2)`, optional. Same sign as `amount` and never larger. Empty means not known. Never inferred from a rate |
| `currency` | ISO code |
| `description` | 1 to 200 characters |
| `expense_date` | `date`. The API calls it `date`. Future dates are allowed |
| `category` | Exactly: Rent, Salaries, Marketing, Packaging, Shipping outside marketplace, Utilities, Software, Professional services, Other |
| `note` | Up to 500 characters, not null, default empty |
| `treatment` | `operating` or `excluded_inventory`. Not null with **no default**, so it is never guessed |
| `reversal_of` | Composite key to an expense in the same organization |
| `idempotency_key`, `request_hash` | See below |
| `version` | Integer, raised on every change (C11) |
| `created_at`, `created_by`, `updated_at`, `updated_by` | |
| `deleted_at`, `deleted_by` | Soft delete. Both set or both null |

### Soft delete and edit history (approved)

- DELETE sets `deleted_at`. Restore clears it and keeps the id, dates and history.
- Lists and totals always filter `deleted_at is null`.
- Each create, update, delete, restore and reversal adds one `expense_revisions` row in the same transaction, with
  the full state after the change, the actor and the time. Amounts inside JSON are strings.
- Triggers write the history and refuse any change to it, even by the table owner.
- The application role may only insert and select on `expense_revisions`. It has no hard delete on `expenses`.

### Reversals

- One live reversal per entry: a partial unique index on `(organization_id, reversal_of) where deleted_at is null`.
- A reversal copies the treatment and category and negates the amount and the VAT amount. The server sets these, and the database
  refuses a reversal that does not match.
- An entry with a live reversal cannot be edited, deleted or reversed. A reversal cannot be edited or reversed.
- Restoring a reversal fails if another live reversal already exists, if the original is deleted, or if the original has
  changed so that the reversal no longer cancels it.
- The reversal of a scheduled entry takes that entry's own date, so it never lowers today's actuals.

### Scheduled rule (approved)

An entry is scheduled when its date is after today in the UAE. It joins actuals at midnight UAE time.

```sql
expense_date > (now() at time zone 'Asia/Dubai')::date as is_scheduled
```

`is_scheduled` is a column of the `app.live_expenses` view, **not a stored column** (C3). Every actual total must leave
scheduled entries out, including totals over all dates. Upcoming operating and upcoming inventory amounts are
separate subtotals.

### Idempotency (approved)

- `unique (organization_id, idempotency_key)`. Two organizations may use the same key.
- The index also covers soft-deleted rows, so a late retry cannot create the entry again.
- `request_hash` covers the operation and its input. The same key and hash return the existing entry. The same key
  with a different hash returns 409. So does a key whose entry has since been deleted.
- It applies to create and to reverse. `upload_batches` uses the same rule for Confirm.

## Upload batches

`uploaded`, `inspected`, `identified`, `mapped`, `validated`, `previewed`, `confirmed`, `processing`, `processed`.

A trigger allows one step forward at a time. A batch can fail from any open state, and can be cancelled or expire only
before it is confirmed. `processed`, `failed`, `cancelled` and `expired` are final. The preview fingerprint is required
from `previewed` on and cannot change after it is set.

## Facts and corrections

Statement facts are never edited. A corrected upload sets `superseded_at` on the old statement and order lines, and the
lines and payouts of a superseded statement no longer count. Costs and bank confirmations are corrected by voiding the
old row and adding a new one. A bank confirmation names the account and the payout number, not a payout row, so it stays when a report
is read again.

## Upload duplicates

`upload_files` is indexed on `(organization_id, sha256)`. A file whose hash belongs to a processed batch is stopped
at Identify, unless rows of that batch still wait for review (see Rebuild in `SYSTEM_ARCHITECTURE.md`). Overlapping statements with different hashes are caught by the statement's natural key: account,
marketplace statement reference and period.

## Column mappings

`app.mapping_is_allowed` lists the only fields that a column may be mapped to. Migration 11 added `amount`, `amount_type` and
`order_status`, which the Amazon.ae reports need. Migration 12 added the fields for Noon. A Noon row holds several amounts, so each
kind has a field: `sale_amount`, `refund_amount`, `net_amount`, `reserve_amount`, `price_adjustment`, `order_subsidy`,
`non_order_subsidy`, `shipping_credit`, `other_amount`, `other_order_fee`, `non_order_fee` and six that start with `fee_`.

## Flexible uploads (migration `20261227002400`)

`statement_lines.line_type` has the value `unmapped`. `upload_batches.member_choices` keeps what the member said about tabs, columns and dates,
and `column_mappings.positions` a layout that was matched by hand. Both hold positions and our own field names only, never a header or a value
of a file. `held_row_decisions` takes a typed amount next to the one that was read, which stays on the held row.

## Quarantine

`quarantined_lines` keeps the reason, the row number, the amount if it could be read, and allowlisted fields. It never
keeps the full raw row, because an unknown column may contain buyer PII. The table has typed columns only. Quarantined lines are in no total.

Migration 14 settled two questions for Process:

- **Sheet:** a workbook can hold the same report on several sheets, so a row is now unique by file, `sheet_number` and `row_number`.
- **Reference:** `statement_ref` is `export-<first day>-<last day>` for an export that names no statement, and `payout-<number>` for a row of a
  payout summary, so that it does not replace the statement with the same number. `period_is_from_rows` is true when the report did
  not state its period.

It also added the new quarantine reasons, `order_lines.printed_vat`, and `order_lines.price_includes_vat`, which is empty until it is known.

Migration 17 added the reasons `other_marketplace` and `duplicate_row`, the mapping fields `marketplace_name`, `fee_total`, `fee_storage`,
`fee_advertising`, `promotion_amount` and `reimbursement`, and `upload_batches.member_currency`. That is the code that a member said for a report
that names none or a wrong one, and empty otherwise.

Migration 19 added `side_records`, `statement_lines.marketplace_sku`, `upload_files.refused_code`, the reason `broken_row`, the mapping fields of the
new reports, and four facts of an order: `order_status`, `other_sku`, `shipping_amount` and `discount_amount`. Its indexes compare order numbers
without `-`, `_` and capitals, in the same way as `plain` in `lifecycle.py`.

Migration 25 added what links the reports of one month: `item_ref`, `awb_ref`, `record_ref`, `other_sku` and two dates on `statement_lines`, `item_ref`,
`awb_ref` and `delivered_on` on `order_lines`, the lists `statement_total`, `balance` and `stock_count` in `side_records`, the reason
`duplicate_reference`, and `upload_batches.seller_refs`. An order row can now have no amount, because Noon's orders export may print none.

Migration 26 made every currency column take any ISO code. It added `upload_batches.currency` (what the amounts are in, as confirmed),
`currency_found`, `currency_note` (the text of the files, only shown) and `currency_note_is_unread`. Uploads from before it were in AED and are
marked so. The code next to an amount stays what it was when the row was saved: reports ask the upload only. Product costs and payout
confirmations are live once per currency.

Migration 27 added the state `reset` and `clear_saved_history(only_account)`. That function is the only way to delete a saved report: the backend
role still has no DELETE right. It takes the workspace from the transaction, works for an owner only, and stops if a raw file is still stored.

The shown result of an import is kept in `calculation_runs` with `engine_version = 'import-1'`. It is not a calculation of a report.

### Decisions about held rows

`held_row_decisions` (migration 18) never changes the row that was read. A trigger allows one live decision for a row, and refuses:

- a classification whose amount is not the amount that was read, or a row without a readable amount in the currency of its report
- a manual adjustment for a row whose amount was read, and one of zero
- any change except taking the decision back, once. Nothing is deleted

A live decision sets `quarantined_lines.resolution`. When a newer import replaces the statement, the decision is copied to the new row with
`carried_from`, and the old one stays. The reason `member_decision` marks a row that the app can read, where a member kept their own decision.

## Buyer PII

No table has a buyer name, email, phone or address. Two places still need care:

- **Order references** identify an order to the marketplace. They are kept because reconciliation needs them (D8).
  The type accepts letters, digits, `-` and `_` only, so an email address or a name with a space does not fit.
- **Free text** in expense descriptions and notes can hold names, for example of staff.
