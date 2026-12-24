# Technical privacy policy

For engineers. It describes required behaviour and what exists today. It is not legal advice or the public policy.

## What is true today

| Statement | State |
| --- | --- |
| Uploads exist | In the API, with no screen yet. Synthetic files only until Gate S |
| A cancelled or refused upload deletes its raw files | Yes, tested. `raw_deleted_at` is set only after the store confirms |
| Raw files are deleted after 24 hours | **No.** Nothing does it until Day 17 |
| Raw files are deleted after processing | Tried at once after saving, and `raw_deleted_at` says whether it worked. Nothing tries again until Day 17. **Do not claim it yet** |
| Expenses are stored on a server | Yes. Only a demo build keeps them in the browser |
| Tenants are isolated | Built and tested, also on staging. Gate S is still open |

**Hard rule (approved).** No screen, document or message may say raw files are removed until the backend enforces it
and the tests below pass. Until then, use planned wording.
`frontend/components/layout/privacy-dialog.test.tsx` guards this. Change that test and the wording together, only after
Gate S.

## Two classes of data

| | Raw files | Normalized records |
| --- | --- | --- |
| Content | The file as uploaded. May contain buyer PII | Allowlisted fields only. No buyer PII |
| Lifetime | Temporary | Kept until the retention rules allow deletion |
| Location | Temporary private storage, never the database | PostgreSQL |
| Backups | Excluded | Included |
| Purpose | Read once, up to Process | Reports and Rebuild |

## Raw-file lifecycle (required, partly built)

Built on Days 11 to 16: rule 1, rule 2 for `cancelled`, `failed` and `processed`, and rule 4. The store is a private bucket in Supabase Storage. The API refuses to use
it when it is public or [keeps versions](https://supabase.com/blog/storage-versioning), because a versioned bucket keeps every
deleted file. Supabase's database backups
[do not include stored files](https://supabase.com/docs/guides/platform/backups).

For Day 17: also list the bucket itself, not only the rows, so that a file without a matching row is found.

1. Store under a random name, encrypted, with no public URL.
2. Delete when the batch ends for any reason: `processed`, `failed`, `cancelled` or `expired`.
3. A separate sweeper deletes anything older than the time limit (24 hours, D7), including after a crash.
4. Set `raw_deleted_at` only after storage confirms the deletion.
5. Never write file contents, cell values or buyer data to logs, error reports or traces.
6. Alert when a file outlives its limit.

Deletion may be claimed only when automated tests prove cleanup after success, a parser error, a killed worker, a
cancelled batch and an abandoned preview, and when the storage provider's versioning and backups are confirmed
not to keep copies.

## Buyer PII (approved: never retained)

- Mapping is an **allowlist**. A new column in a marketplace file is dropped by default. For Amazon.ae orders that includes the city,
  state, postal code and country of the buyer, and the product name. For Noon payouts it includes the bank account (IBAN) and the bank
  reference.
- Never stored: buyer name, email, phone, address, gift message, payment details.
- Preview shows the names of dropped columns, never their values.
- Quarantined lines follow the same allowlist.
- Tests use synthetic files only. Real files never enter the repository.

## Retention

UAE rules generally require records to be kept for at least **5 years for VAT** and **7 years for Corporate Tax**, and
longer in some cases, such as real estate. The Federal Tax Authority [states at least seven years](https://tax.gov.ae/en/media.centre/News/pr.28082025.aspx)
for Corporate Tax. The VAT period is the product owner's figure, supported here only by a
[secondary source](https://www.zoho.com/ae/books/vat/faq/records-and-books-of-accounts/how-long-should-i-maintain-vat-records.html).
A tax adviser should confirm both before launch.

- The seller keeps the duty to retain records. **This app is not their archive**, and because raw files are meant to be
  temporary, it cannot return the originals. The warning stays visible in the app.
- Expenses are soft-deleted and keep their history, so a deletion does not destroy a record.
- Closing an account needs an export step and then keeps records for the legal period (D9). Confirm the details with a tax adviser.
