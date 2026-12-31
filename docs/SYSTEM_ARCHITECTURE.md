# System architecture

**How to read these docs.** The product owner approved them on 2026-12-23. `IMPLEMENTATION_TRACKER.md` lists the
decisions made (D1 to D12) and what is still open.

## Scope

Approved for v1: sellers upload Amazon.ae and Noon statement files, and the app reconciles sales, fees,
refunds and payouts. Every page shows one currency at a time, and nothing is converted. Off-platform expenses are entered by hand.

Not in v1: Stripe, Amazon SP-API, Amazon Ads API and Noon API.

The product never calls marketplace-derived contribution "verified net profit". It is
"Contribution after Marketplace Costs", shown before COGS.

## Components

| Part | Technology | Responsibility | Must never |
| --- | --- | --- | --- |
| `frontend/` | Next.js | Show figures and collect input | Compute a report total, or hold a secret |
| `backend/` | Python, FastAPI, Pydantic | Sessions, membership, ingestion, all financial math | Use a float for money, or trust a tenant id from the client |
| `database/` | Supabase PostgreSQL | Storage, tenant isolation, constraints | Be queried directly by the browser |

```
Browser --cookie session--> FastAPI --app_backend role, one transaction per request--> PostgreSQL
                               |
                               +--> temporary raw-file storage (deletion must be enforced)
```

The browser never talks to Supabase. The expense drawer adds expense amounts in the browser with exact
integers. That is safe only while `GET /v1/expenses` returns every entry (contradiction C7).

## Ingestion pipeline (approved stages)

Upload -> Inspect -> Identify -> Map -> Validate -> Preview -> Confirm -> Process

| Stage | Does | Stops when | Writes financial records |
| --- | --- | --- | --- |
| 1. Upload | Streams the file to temporary storage under size limits and takes its SHA-256 | Too large, or the wrong type | No |
| 2. Inspect | Opens it under resource limits. Reads sheets, encoding, headers and row count | ZIP bomb, macro, encryption, or unreadable | No |
| 3. Identify | Finds marketplace and report type from the headers. The statement period is in the rows, so Validate reads it | Unknown report, or the hash was already processed | No |
| 4. Map | Maps columns to an allowlist. Anything not on it, buyer PII included, is dropped here. Known other spellings of a header are accepted. A missing column is named | | No |
| 5. Validate | Parses dates and Decimals, classifies each line, runs the balance tests. What is unclear is held for review (quarantine) | No row at all, or more than 1,000 statements | No |
| 6. Preview | Shows what was converted, what is held for review and why, the dropped columns, and which earlier imports it replaces | | No |
| 7. Confirm | A member accepts exactly what was previewed | The preview has changed or expired | No |
| 8. Process | Runs inside Confirm. Writes everything in one transaction, keeps the shown result, then deletes the raw files | Any error rolls everything back | **Yes** |

Rules:

- Batch states: `uploaded`, `inspected`, `identified`, `mapped`, `validated`, `previewed`, `confirmed`,
  `processing`, `processed`, `failed`, `cancelled`, `expired`. A batch only moves forward.
- Confirm carries a fingerprint of the preview. If a re-run would give different lines, the server refuses.
- Process is idempotent: confirming twice gives one result.
- Every end state, including `failed`, `cancelled` and `expired`, triggers raw-file cleanup.

## Upload contract (C12)

1. `POST /v1/uploads` starts an upload and returns it. It is a batch in the state `uploaded`.
2. `POST /v1/uploads/{id}/files?file_type=csv|xlsx`, once per file. The body is the file itself, sent as `application/octet-stream`.
3. `POST /v1/uploads/{id}/inspect` opens every file. The upload becomes `inspected`, or `failed` with a `failure_code`.
4. `POST /v1/uploads/{id}/identify` with `{ marketplace_account_id, report_type?, currency?, sheets[]?, month_first?, replace? }` finds the report. The upload
   becomes `identified`, or the answer says in `needs` what the member has to say first: `columns`, `currency` or `replace`.
5. `POST /v1/uploads/{id}/map` accepts the columns that Identify showed. The upload becomes `mapped`.
6. `POST /v1/uploads/{id}/validate` reads every row. The upload becomes `validated`. Nothing of what it finds is stored.
7. `POST /v1/uploads/{id}/preview` reads the rows again and shows the same, with a `preview_fingerprint`. The upload becomes `previewed`. If no row has a date, it asks for the period (`needs_period`).
8. `POST /v1/uploads/{id}/confirm` with `{ preview_fingerprint, use_report[]?, rows[]?, labels[]?, rebuild_anyway?, other_seller? }` and an `Idempotency-Key` header saves it. The upload becomes `processed`.
9. `GET /v1/uploads/{id}/result` shows what was saved, as it was at that moment.
10. `GET /v1/analytics` adds up the saved statements. `/uploads?result={id}` in the app opens the result behind one of them.
11. `GET /v1/uploads/{id}` shows how far it is. `POST /v1/uploads/{id}/cancel` ends it.

```
Upload      id, state, failure_code | null, report_type | null, created_at, files[]
UploadFile  id, file_type, size_bytes, sha256, created_at, raw_expires_at, raw_deleted_at | null, refused_code | null
Inspection  upload, files[] { file_id, problem { code, detail } | null, encoding, delimiter, sheets[] }
Sheet       name | null, is_hidden, rows, columns, header_row | null, headers[], formula_cells
Identification  upload, marketplace_account_id, report_type | null, files[] { file_id, problem | null, sheets[], reports[] }
            its sheets: name | null, is_hidden, report_type | null, is_used, header_row, columns[] { header, field | null },
            missing_columns[], double_columns[]
Reading     marketplace_account_id, report_type, rows { read, converted, ignored { reason: count }, held_for_review },
            converted { totals[], statements[], payouts[], orders | null,
                        side_records[] { kind, state, rows, amount, rows_without_amount } },
            file_notes[] { file_id, code, detail },
            held_for_review { rows, amount, reasons[] { reason, detail, rows, amount },
                              unknown_labels[] { label, rows, amount }, items[] (the first 100) },
            to_check_on_a_live_export[] { code, detail }
            its statements: statement_ref | null, period_start | null, period_end | null, period_is_from_rows, unclear[],
            totals[] { line_type, lines, amount }, held_amount, read_total, stated_total | null, difference | null, balance
Validation  upload, problems { file_id: { code, detail } }, and a Reading
Preview     a Validation, preview_fingerprint | null, replaces { statements[] { statement_ref, lines, total }, order_lines, side_records },
            dropped_columns[] and missing_columns[] { file_id, sheet | null, headers[] },
            unused_sheets[] { file_id, sheet | null, report_type | null }, seller { found[], known[], is_other }
Result      upload, confirmed_at, replaced (as `replaces`), and a Reading
UploadList  uploads[], limits { max_file_bytes, max_files, file_types[] }
```

- **File name:** never sent or stored, because it can hold a person's name. The screen can keep it in the browser and match the
  file by `sha256`.
- **Retries:** sending the same file to the same upload again answers 200 with the first one, and stores it again if it was cut
  off. No `Idempotency-Key` is needed.
- **`raw_deleted_at`:** null means that the raw file may still exist. The screen must not say that a file is gone before it is set.
- **Limits:** 20 MB a file, 20 files an upload, 20 open uploads and 200 MB of waiting files an organization, 2 files at the same time
  an organization and 4 in total. A file is cut off after 20 seconds of silence or 5 minutes. After a refusal the API reads up to 30 MB more, so that
  the browser gets the reason and not a broken connection.
- **A bad file is set aside** and the others go on (D22). Its raw file is deleted at once, `refused_code` says why, and `audit_events` has the
  code. The upload ends only if no file with the report is left. The first look goes by content, so a wrong ending such as `.dat` does not matter.
- **`file_notes`** say what was odd about a file without stopping it: letters that could not be read, rows with broken quotes, links to other
  workbooks (never followed) and embedded files (never opened).
- **What Inspect finds is shown and not stored.** In a file without a header row, the first line is data and can hold a buyer's name.
  `header_row` is a guess until Identify knows the report.
- **One report type for each upload.** `files[].reports` says what else the files hold. The page then starts an upload for each of the other
  reports, with only the files that have it, and shows all of them in one list (`components/uploads/folder.tsx`, D38). Nothing is set aside because
  another file came with it.
  A sheet that is not used is listed with `is_used: false`, so the screen can say that nothing of it is imported. Summary and anomaly tabs are left out
  unless the member chooses them.
- **Known reports** are in `backend/app/reports.py`:

  | Report | Headers from |
  | --- | --- |
  | Amazon.ae settlement (V2), Amazon.ae all orders | The demo workbook |
  | Noon statement report, Noon payout summary | The demo workbook |
  | Noon statement detail report | [Noon's help page](https://helpcenter.noon.partners/en/category/finance-and-payments/new-statement-detail-report) |
  | Noon transactions export | [Noon's help page](https://helpcenter.noon.partners/en/category/finance-and-payments/understanding-the-transaction-view), and the other names that the product owner noted |
  | Settlement overview | The product owner's own table. It fits an account of either marketplace |
  | Noon orders | Noon describes its orders export without printing the headers, so the names are likely ones. To check on a live export. The amount is the value of all units, never the price of one (D37) |
  | Amazon FBA customer returns, FBA reimbursements | Names in public descriptions of these reports. To check on a live export |
  | Refund or adjustment log, payout or reserve schedule | Any table that names an order or a statement, a status, a date and an amount |
  | Tax invoice for fees | The sheet `UAE_Fee_Tax_Invoice` of the demo workbook |
  | Noon statement of account, fee invoices and credit notes, stock reconciliation | The product owner's test files of 2026-12-30, whose layouts are assumed. To check on a live export |
  | Bank statement, product costs | Common names of such columns. Of a cost list only the product codes and the cost of one unit are kept |
- **`GET /v1/reconciliation`** (`backend/app/reconciliation.py`) compares the saved reports of a range: statements with the statement of account
  and the invoices, payouts with the bank statement, the closing balance, delivered items, and payments for lost stock. It works everything out when
  asked, so the reports can come in any order.
- **A report that was saved before** is not saved twice by accident. Identify says so, and goes on if the member sends `replace: true` (D34).
  While rows of it still wait for review, it goes on by itself: see Rebuild below. Judged by file and report type together.
- **An unknown layout** is not refused. Identify answers `needs: "columns"` with what each column looks like and a suggestion. The member matches
  them once, and `column_mappings.positions` remembers it for that account (`backend/app/choices.py`).
- **Identify and Map** look at headers only. A header that the app does not know is shown once and never stored. `column_mappings`
  keeps the app's own names, and one version for each layout of a report.
- **What still ends an upload,** if no other file is usable: an empty or damaged file, a password, macros, a file over the safety limits, no table,
  no rows at all, and more than 1,000 statements. Its raw files are deleted. A wrong marketplace account does not end it.
- **Nothing to save:** if no row was converted, Confirm answers 409 and the upload stays open. A cancelled upload, or an old import that saved no
  row, never blocks the same file.
- **Currency** (`backend/app/currencies.py`): Identify looks for it in headers, cells and notes. If the files name none, name several, or say it
  unclearly, it answers `needs: "currency"` with what it found, and settles nothing until the member says a code. That answer is kept in
  `upload_batches.member_currency`. Confirm always needs `currency`, and answers 409 if it is not the one of the preview.
- **Changing it later:** `PUT /v1/uploads/{id}/currency` with `{ currency, instead_of }` changes one field of the upload and no amount, so the report
  leaves the pages of the old currency and counts once in the new one. The audit log keeps both codes.
- **Reset** (`backend/app/history.py`): `POST /v1/uploads/{id}/reset` with `{ was_saved }` takes a saved report back. Its rows are marked as
  replaced and its state is `reset`, so it counts nowhere and its files can be saved again. One that is not saved yet goes back to `inspected`
  with its files, and what was read or chosen is forgotten.
- **Clear:** `GET /v1/saved-history` counts and `POST /v1/saved-history/clear` deletes the ended uploads of one account, or of the workspace if
  `marketplace_account_id` is null, with everything saved from them. For owners only. It needs `confirm: "CLEAR"` and the number of uploads
  that the person saw. Expenses, product costs, accounts, remembered columns, open uploads and the audit log stay.
- **Reports:** each takes `currency` and answers with the one it shows. Without it, that is the currency of what was saved last.
  `GET /v1/currencies` lists those in use.
- **The header row** is the one with at least three known names, or else the fullest of the first rows. Banners above it do not matter.
- **Other layouts of a known report** are held to one rule: the same figures, and no row held. `tests/backend/test_layout_drift.py` writes the two
  sample reports of the product owner in 80 other ways (order and names of columns, dates, amounts, signs, separators, encodings, Excel
  sheets) and compares each with the original. A real export that is read wrongly gets a case there first.
- **Fees without a minus sign:** each Noon row tells by its own total. An Amazon settlement is read that way only if no fee of a sale is below
  zero and its amounts do not give the stated total. `file_notes` then has `fees_positive`.
- **Notes and totals around a table** are counted under `rows.ignored` as `note_row` and `total_row`.
- **Headers with one typo** are accepted if they have at least 8 letters and are like one known name only. The preview shows which field each
  header was taken for.
- **Everything else is converted or held.** An odd row, label or header never ends an upload (the product owner's rule of 2026-12-24).
  `rows.read` is always the sum of converted, ignored and held rows. The rules are in `FINANCIAL_ENGINE_SPEC.md`.
- **The screen shows both sides:** `converted` and `held_for_review`, with the reasons. Also `to_check_on_a_live_export`: the open questions
  that only a real export can answer. They stop nothing.
- **Confirm saves exactly the preview.** The fingerprint covers every row, how it was read, and what it replaces. If anything of that
  changed, Confirm answers 409 and saves nothing. Send the same `Idempotency-Key` again on a retry: it gives the same answer.
- **Replacing:** a statement with the same number, or an order line with the same order and SKU, takes the place of the earlier import.
  The preview lists that first. The old rows stay in the database and no longer count.
- **`balance` is `not_possible`** if the report states no total of its own, as in all Noon statement reports. The screen must not show that as passed.
- **Sizes and counts** are JSON numbers. They are never money.

## Orders and where their money stands (`backend/app/lifecycle.py`)

`GET /v1/analytics/orders?from&to&marketplace&stage&match&statement_id&q&offset` gives a strip for the whole range and 50 items a page. An item is one
product of one order of one account. `GET /v1/analytics/orders/{account_id}/{order_ref}` gives one order step by step. Nothing is stored:
both are worked out from the saved reports at each request, so a new upload or decision counts at once. The rules are in
`FINANCIAL_ENGINE_SPEC.md`.

- The strip adds up to the net payout of the Analytics page exactly. Filters change the list and never the strip.
- It says nothing about a live connection, because v1 has none. "Settled" means that a saved statement has the order.
- Statements saved before migration 19 have no product code on their lines. Their orders match as "product not named".
- With 20,000 orders in the range an answer takes about 2 seconds on a developer's computer (measured on 2026-12-25). Store the
  result per upload if sellers get much larger.

## Rebuild and Enrich are separate operations

Approved: the two are kept apart. The definitions below were approved as D5.

| | Rebuild | Enrich |
| --- | --- | --- |
| Purpose | Recalculate reports from records already stored | Add facts the statements do not contain |
| Input | Normalized statement, order and payout lines | COGS, bank confirmations, expenses, listing matches |
| Changes statement facts | Never | Never |
| Result | A new calculation run. The previous one is kept | New rows, then reports are marked stale until a rebuild |
| Can improve a status to `matched` | Yes, if the balance tests pass | Only for the payout, through a bank confirmation |

**Consequence of temporary raw files:** Rebuild cannot re-read a file that has been deleted. A parser fix
reaches old data only through quarantined lines or a new upload. The upload screen must say so.

### How held rows are cleared (Day 22, chosen by the product owner)

Two ways, side by side (`backend/app/decisions.py`, `backend/app/rebuilding.py`):

| | By hand | The same file again |
| --- | --- | --- |
| Needs the file | No | Yes. It is deleted after 24 hours like any other |
| Result | A decision beside the held row | A new import with the rules of today, which replaces the earlier one |

- **The same file is accepted again** only while rows of its newest import wait for a decision, for the same account, with all files of
  that upload together. Otherwise Identify ends the upload with `already_processed` and says why.
- **Preview shows `rebuild`:** what was converted, waiting and decided before and now. If both readings are the same, Confirm answers 409.
- **Decisions by hand are protected.** Preview lists each one with its fate:

  | Fate | Meaning |
  | --- | --- |
  | `kept` | The row is still held, so the decision goes with it |
  | `no_longer_needed` | The app now reads the row exactly as the member did |
  | `conflict` | The app now reads it differently. The decision stays, unless the member sends its id in `use_report` with Confirm |
  | `cannot_be_kept` | The row is gone, or its amount changed. It ends, and the preview says so first |

- **In another file for the same statement** a decided row is found by reference, order, SKU, day and amount, and only if one row fits.
- **Audit trail:** the calculation run of the import keeps both sides and every decision. `audit_events` has who decided, took back, carried
  over or rebuilt, with ids and codes only. The replaced import stays in the database.

| Method and path | Notes |
| --- | --- |
| GET `/v1/uploads/{id}/held-rows` | As they are now. The result of an upload shows them as they were when it was saved |
| POST `/v1/uploads/{id}/held-rows/decide` | `{"row_ids", "classification", "amount"}`. All rows or none. `amount` only for one row without a readable amount |
| POST `/v1/uploads/{id}/held-rows/reopen` | `{"row_ids"}`. The rows wait again and count nowhere |

## Time

- The business day is `Asia/Dubai`. Periods are inclusive calendar dates, as in `frontend/lib/period.ts`.
- Timestamps are stored as `timestamptz`. The UAE date is derived, never taken from the server's local time.
- A scheduled expense is one dated after today in the UAE. It is computed at read time, never stored.

## API surface

The frontend already calls these. Request and response shapes are in `frontend/lib/types.ts` and are checked at
runtime by `frontend/lib/contract.ts`.

| Method and path | Notes |
| --- | --- |
| POST `/v1/auth/password-link` | Public. `{"email"}`. 202 `{"requested":true}` whether or not there is an account. 503 while no email can be sent, 429 after 5 an hour from one address or 3 for one email |
| POST `/v1/auth/password` | Public. `{"token","password"}`. 200 `{"me","other_devices_signed_out"}`: every other session ends, and this browser is signed in. `me` is null if that sign-in failed. The token is ours or an access token from one of Supabase's own links. 410 for a used or old link, 422 for a password under 12 characters or one that is easy to guess |
| POST `/v1/members` | Owners. `{"email","role"}`. `invitation` is `link` (they choose a password), `notice` (they have an account), `not_sent`, or null if the server has no email |
| POST `/v1/members/{user_id}/invitation` | Owners. A new link for a member who never used one. 204. 409 if they did, 404 for someone else's member |
| POST `/v1/auth/organization` | For a session that has no workspace left. Gives the person an empty one of their own and answers like `me`. With a workspace it changes nothing. A sign-in and a new password do the same by themselves (D31) |
| PUT `/v1/organization` | Owners. `{"name"}`. 204. Renames the workspace |
| GET `/v1/overview?from&to&marketplace` | A figure has `lowest`, `highest` and `amount`, which is null while only the range is known |
| GET `/v1/advisor/flags?marketplace&from&to` | Codes and numbers only. Both dates or none. The frontend has the words and the links |
| GET `/v1/payouts?from&to&marketplace` | One row for each account and payout number |
| POST `/v1/payouts/confirm` | `{"account_id","payout_ref","expected","bank_amount","received_on"}`. 409 if `expected` is out of date or the payout is confirmed. The same again answers 200 |
| POST `/v1/payouts/take-back` | `{"account_id","payout_ref"}`. 204, also when nothing was confirmed |
| GET `/v1/fees?from&to&marketplace` | Fees and refunds by printed name, and unusual commissions |
| GET `/v1/products?from&to&marketplace` | Products, their costs and what is missing |
| POST `/v1/products/costs` | `replaces` is the id of a cost from the same day that is corrected. 409 without it |
| POST `/v1/products/costs/{id}/take-back` | 204 |
| POST `/v1/leads` | Public, without a sign-in. 202 `{"received":true}` only once the email service took it, also for a repeated message. 503 says that it is saved and why it was not emailed. 422 names what to change in a message that looks like an advert. 429 after 5 an hour from one address or email, and 60 a day in all |
| POST `/v1/issues` | "Report an issue", for every member, viewers too. Takes a kind, a text of up to 2,000 characters, the path of the page, the version, the window size and a time, and refuses any other field. 202 `{"reference"}` only once the email service took it. The text is redacted on both sides (`redaction.py`, `redaction.ts`), and no copy is saved. 429 after 5 an hour from one person, 10 from one organization, and 15 a day in all |
| POST `/v1/products/join` | `{"account_id","sku","to"}`. `to` null separates the code again |
| GET `/v1/exports/{kind}?from&to&marketplace` | A CSV file: `statement-lines`, `held-rows`, `orders`, `payouts`, `products` or `expenses`. The rows that count add up to the net payout of the same range. 422 rather than a shortened file, 429 with `Retry-After` |
| GET `/v1/exports/everything` | Owners only. A ZIP file with every saved record of every date, also replaced and deleted ones |
| GET, POST `/v1/expenses` | GET returns every live entry. Optional `from` and `to` narrow the actual totals only |
| PUT, DELETE `/v1/expenses/{id}` | 409 while a live reversal exists. DELETE is soft and answers 204 |
| POST `/v1/expenses/{id}/reverse` | Optional body `{"date"}`. Needs an `Idempotency-Key` |
| POST `/v1/expenses/{id}/restore` | 409 if a reversal no longer fits its original |
| DELETE `/v1/expenses/samples` | See C10 |

An older backend answers a report that it does not know with 404. The frontend then says so and shows no figure in their place.

The frontend has an upload screen. The edit
history of expenses is stored and has no screen yet.

## Contract contradictions

Found by comparing `frontend/lib/contract.ts`, `api.ts` and `types.ts` with the approved backend rules.

| # | Contradiction | Resolution | Needed by |
| --- | --- | --- | --- |
| C1 | The backend needs an `idempotency_key`. The frontend never sends one | Done: each form attempt and each reversal has one key, and a retry sends the same key and details | Done |
| C2 | Cookie mutations need CSRF protection. The frontend sends cookies and no token | Done: `api.ts` sends `X-CSRF-Token` with every change | Done |
| C3 | A stored `is_scheduled` goes stale at midnight, and PostgreSQL does not allow the current date in a generated column | Compute it in the query. The frontend works from the date and ignores extra fields, so nothing breaks | Day 2 |
| C4 | Pydantic writes `Decimal("1E+3")` as `"1E+3"` and keeps extra decimals. The contract rejects both. The comment in `api.ts` saying no encoder is needed is wrong | Done: `Money` and `MoneyInput` in `backend/app/money.py` | Day 4 |
| C5 | FastAPI's 422 `detail` is a list. `api.ts` shows only a text `detail`, so the reason is lost | Done: `backend/app/errors.py` returns a text `detail` for every error | Day 4 |
| C6 | No sign-in, organization choice or 401 handling exists, but membership must be verified | Done: sign-in, organization chooser, and a return to sign-in on 401 that keeps a half-typed entry | Done |
| C7 | The browser adds up the whole expense list. A paged list would show a wrong total with no warning | Done: every total on screen comes from the server. `from` and `to` narrow the actual totals | Done |
| C8 | Codes are closed lists, and one unknown value rejected the whole response | Done for uploads and analytics: `backend/app/codes.py` writes `frontend/lib/codes.ts`, and a test fails if they differ. An unknown code becomes "unknown" or the most careful answer (never a match), with a `console.warn` line that has the field and the code only. Amounts, dates, marketplaces and roles stay strict | Every change |
| C9 | Net sales are ex-VAT, but expenses do not say whether they include VAT | Settled (D3): `amount` is the amount paid, with an optional `vat_amount` that a person enters | Done |
| C10 | The contract requires `is_sample`, and `api.ts` can delete samples. A real database must hold no samples | No column. The API returns `false`, so the frontend never offers to delete samples and the backend has no such route | Done |
| C11 | PUT has no version, so the last of two editors silently wins | Done: an edit sends its `version`. On 409 the typed text stays, and the person can load the saved entry | Done |
| C12 | Uploads have no types or endpoints | Done: see "Upload contract". The types, checks and client are in `frontend/lib/`, the steps in `frontend/lib/uploads.ts` and the screen in `frontend/components/uploads/` | Done |
| C13 | `api.ts` expects `GET /v1/expenses` to be a plain list. With totals, it is `{"expenses": [...], "totals": {...}}`, which `contract.ts` rejects | Done: `listExpenses` reads the new shape | Done |

What already matches: two-decimal strings, `ROUND_HALF_UP` (the frontend also rounds half away from zero), soft
delete with restore, reversal locking, the nine categories, the two treatments and the UAE-date rule.

## Phase 2 integration seams

No Phase 2 code, credentials or empty tables in v1. Only these seams are kept:

| Seam | v1 | Phase 2 |
| --- | --- | --- |
| Source adapter: produces typed lines from an input | File parsers | Amazon SP-API, Noon API |
| `source_type` on `upload_batches` | Always `file` | Adds API sources |
| Cost enrichment | Manual COGS and expenses | Amazon Ads API |
| Entitlement check: one function called before Process | Always allows | Stripe |

An API source must enter at Map and pass Validate, Preview and Confirm like a file.
