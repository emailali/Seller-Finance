# Technical privacy policy

For engineers. It describes required behaviour and what exists today. It is not legal advice or the public policy.

## What is true today

| Statement | State |
| --- | --- |
| Uploads exist | In the API and on the Uploads page. Synthetic files only until Gate S |
| A cancelled or refused upload deletes its raw files, and so does a file that is set aside | Yes, tested. `raw_deleted_at` is set only after the store confirms |
| Raw files are deleted after 24 hours | Yes, tested. The cleanup runs every 5 minutes, so a file can wait a few minutes longer |
| Raw files are deleted after processing | Yes, tested. At once, and the cleanup tries again if the store did not confirm it |
| Expenses are stored on a server | Yes. Only a demo build keeps them in the browser |
| Tenants are isolated | Built and tested, also on staging. Of Gate S only the reviewer's sign-off is open |

**Hard rule (approved).** No screen, document or message may say raw files are removed until the backend enforces it
and the tests below pass. Until then, use planned wording.
`frontend/components/layout/privacy-dialog.test.tsx` guards this. Change that test and the wording together, only after
Gate S.

## People who write through the interest form

Name, email, region and notes are saved in `outreach.leads`, apart from the workspaces of customers and from marketplace data. They are
used to answer the message only, are never written to a log, and are deleted by hand when the person asks or the contact ends. With
`RESEND_API_KEY` set, a copy goes to the product owner by email through Resend. The form says what happens with the details.

## Two classes of data

| | Raw files | Normalized records |
| --- | --- | --- |
| Content | The file as uploaded. May contain buyer PII | Allowlisted fields only. No buyer PII |
| Lifetime | Temporary | Kept until the retention rules allow deletion |
| Location | Temporary private storage, never the database | PostgreSQL |
| Backups | Excluded | Included |
| Purpose | Read once, up to Process | Reports and Rebuild |

## Raw-file lifecycle (required, built)

Built on Days 11 to 17: all six rules. The store is a private bucket in Supabase Storage. The API refuses to use
it when it is public or [keeps versions](https://supabase.com/blog/storage-versioning), because a versioned bucket keeps every
deleted file. Supabase's database backups
[do not include stored files](https://supabase.com/docs/guides/platform/backups).

### The cleanup (`backend/app/cleanup.py`, migration 15)

It runs in the API, at the start and then every 5 minutes, and does three things:

1. **Ends overdue uploads.** When the oldest file of an open upload reaches its limit, the upload becomes `expired`. One without
   files ends after 24 hours. An upload that is saving something at that moment is taken in the next run.
2. **Deletes the files of every upload that has ended**, and marks each one after the store confirmed it. What fails is tried again
   in the next run, for as long as it takes.
3. **Looks at the bucket itself once an hour.** A file that no waiting upload knows is deleted after an hour. That covers a
   file that arrived after its own deletion, and one that a restored database backup has forgotten.

`GET /health/cleanup` answers 503 when a file is more than an hour over its limit, or when no run has finished for an hour. The
workflow **Monitor** asks it every three hours and opens an issue, which is the alert of rule 6.

Known limit: the cleanup lives in the API. While the API is off, nothing is deleted. It catches up when it starts.

| Case | Test in `tests/backend/test_cleanup.py` |
| --- | --- |
| Success | `test_a_crash_between_the_end_and_the_deletion[save]`, and `test_importing.py` for the normal way |
| Parser error | the same test with `[refuse]`, and `test_inspection.py` |
| Killed worker | `test_a_killed_api_is_cleaned_up_by_the_next_one` ends the real server with SIGKILL |
| Cancelled batch | the same test with `[cancel]` |
| Abandoned preview | `test_an_abandoned_preview` |
| Store down, or one file that cannot be deleted | `test_a_store_that_is_down_is_asked_again`, `test_one_file_that_cannot_be_deleted_does_not_block_the_others` |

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
  reference. From a returns report the comments of the customer are dropped, and from a tax invoice all names and tax numbers.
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
