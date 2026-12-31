# Implementation tracker

Last updated 2026-12-26. Status: **the build is complete, staging only.** Real seller data waits for the reviewer's sign-off and the check of
real exports. See `RELEASE_SIGN_OFF.md`.

## Complete

- [x] Frontend shell: design system, navigation, Overview, expense drawer
- [x] Frontend audit: critical and high findings fixed, with regression tests
- [x] Future-dated expenses: tagged Scheduled / Future, separate upcoming subtotal, left out of actuals until the UAE date
- [x] Day 1: monorepo and documents. 28 of 28 frontend tests pass from `frontend/`
- [x] Day 2: migrations for the 19 tables, `app_backend` and row-level security. Applied, rolled back and attacked on
  PostgreSQL 17.6 (Supabase image) and plain PostgreSQL 17
- [x] Day 3: tenant policies also check active membership (D13), 525 database tests in `tests/db/`, and a CI workflow. It
  first ran on GitHub on Day 10
- [x] Day 4: FastAPI skeleton in `backend/` with settings, connection pool, `/health`, `/ready`, the money type (C4) and the
  error format (C5). 206 tests in `tests/backend/`
- [x] Day 5: sign-in, server-side sessions, CSRF protection (C2), organizations, members and the three roles (C6), with
  two migrations and the `sessions` table. 352 tests in `tests/backend/` and 575 in `tests/db/`
- [x] Day 6: expense list with totals, create with an idempotency key (C1), and update with a version (C11). Every change is
  in the history. 471 tests in `tests/backend/`
- [x] Day 7: expense delete, restore and reverse, with the scheduled rule tested on both sides of midnight in the UAE.
  519 tests in `tests/backend/`
- [x] Day 8: the frontend works with the real backend: sign-in, organization choice, period totals from the server, versions,
  idempotency keys, CSRF token and VAT. 59 frontend tests and 526 tests in `tests/backend/`
- [x] Day 9: 22 contract tests run the frontend's own API client and `contract.ts` against the live API on PostgreSQL 17,
  including a genuine 500. They have their own CI job
- [x] Day 10 code: sign-in through Supabase Auth, member emails (D15), sign-in limits, and organizations created only with an
  administrator command (D14). Works on staging
- [x] Day 11: the upload contract (C12), streaming upload with limits, private storage, and cancelling with a confirmed deletion.
  Works on staging
- [x] Day 12: Inspect opens each file in a locked-down process and refuses dangerous or damaged ones. Works on staging
- [x] Day 13: Identify and Map for the Amazon.ae settlement (V2) and all orders reports. Only listed columns are kept.
  Works on staging, where migration 11 is applied
- [x] Day 14: Identify and Map for Noon: the demo statement and payout summary, and the two exports that Noon documents.
  Works on staging, where migration 12 is applied
- [x] Day 15: Validate reads every row, quarantines what it does not understand and runs the balance tests. It stores nothing.
  Works on staging, where migration 13 is applied

- [x] Day 16: Preview, Confirm and Process. Only what a member confirmed is saved, once, and all of it or nothing. The parser converts
  every row it understands and holds the rest for review with the reason (rule of 2026-12-24)
  Works on staging, where migration 14 is applied
- [x] Day 17: raw files are deleted when their upload ends and at the latest after 24 hours, for every organization and after any crash.
  Runs on staging, where migration 15 is applied
- [x] Day 18: the upload screen. A member chooses an account and files, sees the converted rows next to the ones held for review, and
  confirms. Live on staging. Each report of a workbook can now be saved with an upload of its own. Before, saving one report blocked the others
- [x] Fix of 2026-12-24: the product owner's settlement file had every row held. Rows wholly in quotes and rows without a posted date are now
  read, unusual statement numbers are accepted, and a held row says which number is wrong and why. Migration 16
- [x] Day 19: the exact-decimal calculation core (`engine.py`) and the VAT fields (`vat.py`). Confirm saves the VAT fields. The
  Overview shows the figures since Day 23
- [x] Day 20: Family 1 balance tests (`balance.py`). Confirm reads back what it saved and undoes it if anything differs from the preview.
  Statements are checked against their own total and Noon's list of payouts
- [x] Analytics page, asked for on 2026-12-24 beside Day 20 (`analytics.py`, `frontend/components/analytics/`). The status shows saved files, because v1 has no connection to the marketplaces

- [x] Audit and hardening of uploads, checks and analytics, asked for on 2026-12-24: the owner's sample files are tests
  (`tests/fixtures/synthetic/`, `tests/backend/test_samples.py`), one list of codes for both sides, simple formulas, settlement overviews, no
  whole-file refusal over a row, and every step from gross sales to the payout. Migration 17
- [x] Orders and the way of their money, asked for on 2026-12-25 before Day 23 (`lifecycle.py`, migration 19): matching with a stated
  confidence, five stages, one page for each order, six more kinds of report, VAT in three tiers, and files that are set aside instead of
  ending the upload. Tests in `test_lifecycle.py` and `test_side_lists.py`. 28 errors planted in the code were all caught
- [x] Day 23: the Overview and Advisor pages show real figures and flags (`overview.py`, `flags.py`). The contribution reads decisions by
  hand and is a range while VAT is unknown. No migration

## Open checks on a live export

A gate before the first real seller, set by the product owner on 2026-12-24. They stop no conversion, and every result lists them.

- [ ] Whether Noon writes fees and deductions as negative numbers
- [ ] Which header real Noon exports use for the partner SKU
- [ ] Whether Amazon's `item-price` in the orders report includes VAT
- [ ] How dates are written, such as 01/02/2026
- [ ] Which labels real Amazon settlements use
- [ ] Whether Noon's sales amounts include VAT (added on Day 19)
- [ ] Whether Amazon's fees include VAT (added on Day 19)
- [ ] Which headers Noon's orders export uses (added with the orders page)
- [ ] Which headers and dates Amazon's returns and reimbursement reports use (added with the orders page)
- [ ] Which sheets and headers Noon's statement of account, fee invoices, stock reconciliation and orders export have (added on 2026-12-30).
  The test files of that day assume them
- [ ] How Noon shows a partial refund, and whether it gives the referral fee back with a return (added on 2026-12-30)

## Open decisions

None blocks the release. These were chosen on Days 11 to 26 and in the hardening, and can still change:

- A payout that differs from the bank by any amount is shown as a difference, and changes no other figure
- A commission counts as unusual when its rate is at least 1 percentage point and AED 1.00 away from the usual rate of the same product,
  and only from three whole sales on
- The cost of a product is the one of the day of the sale. Units come from the orders report. Without one, no result after costs is shown
- While the VAT of a line is unknown, the Overview shows the lowest and highest possible contribution, and nothing between them
- The Advisor page follows the dates and marketplace at the top, like every other page
- A Noon shipping credit that a member decides by hand is an adjustment, as it is when the report states it
- The same file is accepted again only while rows of it wait. If a member decided about all of them, they first take one decision back
- An order that is on no statement is "Awaiting payout" until a saved statement ends more than 30 days after the sale, and then "Unverified"
- A sale posted from 2 days before to 90 days after the order date is an exact match. Outside of that it is a probable one
- A row that names Noon inside an Amazon settlement is held, although the note in the owner's stress test calls it OK
- A currency is asked for when a report states none, and never assumed
- For overlapping days of one Noon account, Analytics adds up only the most detailed kind of report
- The fee drag uses fees as printed. If Amazon's fees turn out to include VAT, that VAT is in it
- Statements that were saved before Day 19 keep unknown VAT. Import them again to fill it in

- Raw files wait in a private Supabase Storage bucket, which the API makes itself
- An organization can have 10 open uploads and 200 MB of waiting files
- One bad file is set aside with the reason, and the other files of the upload go on
- One upload holds one type of report. A workbook with several needs one upload for each
- The screen also takes .txt files, because Amazon gives settlements out that way. They are read as CSV
- The bank statement sheet of the demo workbook is not read, because a member confirms a payout by hand (Day 24). Its columns hold an
  IBAN and free bank text
- The public page is the front page of ledgerpulse.org, and the app is at app.ledgerpulse.org. One web service answers for both (D30)
- Leads are kept until the product owner deletes them in Supabase
- A date such as 01/02/2026 is read only if other dates in the same file prove the order. Otherwise the row is held
- When the oldest file of an upload is 24 hours old, the whole upload ends, also if other files are newer
- A newer import of the same statement or order line replaces the older one. The preview says so first
- A row on the last day of an earlier Noon export is held, because it may already be saved
- A statement that does not balance can go on to Preview, with its difference shown
- A CSV file in an older encoding is refused with the advice to save it as CSV UTF-8

## Decisions made

All approved by the product owner on 2026-12-23.

| # | Decision |
| --- | --- |
| D1 | The 19 tables in `DATABASE_DESIGN.md` |
| D2 | Design 3 and Gate S in `SECURITY_THREAT_MODEL.md` |
| D3 | Expenses record the amount paid, plus an optional `vat_amount` that is never inferred |
| D4 | Refunds reduce net sales. Fees kept on refunds are costs |
| D5 | Rebuild and Enrich as in `SYSTEM_ARCHITECTURE.md` |
| D6 | Status order as in `FINANCIAL_ENGINE_SPEC.md` |
| D7 | Uploads: 20 MB, and a 24-hour limit for raw files |
| D8 | Keep marketplace order references, with no other buyer data |
| D9 | When an account closes: export, then keep records for the legal period. Ask a tax adviser |
| D10 | Backend-issued `HttpOnly` cookie session, app and API on one site |
| D11 | Roles: owner, accountant, viewer |
| D12 | The 30-day plan below |
| D13 | Tenant policies also require an active membership for `app.user_id`. Background jobs act as a member |
| D14 | Accounts are invite-only in v1. Organizations are set up by hand after payment, or since D31 at a first sign-in. Supabase sign-ups stay off, and Stripe waits for Phase 2 |
| D15 | The member list shows emails read from Supabase Auth at display time. No `app` table stores them |
| D16 | A sign-in lasts 12 hours. `SESSION_HOURS` changes it, up to 7 days |
| D17 | Supabase Auth checks the email and password, and the backend issues its own session cookie |
| D18 | A 20th table, `sessions`, so that a session can be ended at once |
| D19 | Reimbursements and penalties stay out of the contribution. They are a step of their own before the payout |
| D20 | Held rows are cleared by hand or by uploading the same file again. Decisions by hand are protected in a rebuild, and conflicts are shown first |
| D21 | A row without a readable amount is only cleared by a separate manual adjustment |
| D22 | A file is refused only if nothing of it can be used or it is unsafe: empty, damaged, a password, macros, no table, or saved before without waiting rows. The safety limits against ZIP bombs stay |
| D23 | The public page shows no prices: one line for each of Starter, Growth and Scale, and since 2026-12-25 the line "Tailored to your store volume — lock in your founding rate before anything is billed." |
| D24 | Contact is a form that saves a lead. A personal mailbox is never published |
| D25 | On 2026-12-25 the product owner removed the "invented data" notes and the record-keeping note from the public page, and the three example cards got an "Example" tag. Both stay inside the app, and what the page says about real files stays a plan until Gate S |
| D26 | The form thanks a visitor only when the email service took the message. Before, it did so once the message was saved, and the first test message of the owner was saved and never emailed |
| D27 | Junk on the interest form is delivered under its own subject and not thrown away, unless it is an advert that the visitor can correct. The public pages keep the address of the staging app until the product owner names another |
| D28 | Since 2026-12-25 the product is called LedgerPulse. The old working name belongs to a US company, so it is used nowhere, and "seller ledger" only means the thing that the guides explain. FeeDiff names the check of a report's rows against the payout, and is never part of the product's name. The repository and the services keep `seller-finance` in their names |
| D29 | On 2026-12-25 the product owner replaced the three lines under the main button of the public page. They say that other sellers cannot see a report, and not that nobody can: whoever runs the database can read what is saved in it |
| D30 | Since 2026-12-25 the public pages are at ledgerpulse.org and the app stays at app.ledgerpulse.org. The public address may send the interest form to the API and nothing else, so it is not in `ALLOWED_ORIGINS` |
| D31 | On 2026-12-27 the product owner asked that an account from the Supabase dashboard works alone. Whoever signs in and is a member nowhere becomes the owner of an empty organization, made in the same transaction as the session. The backend does it and not a trigger on `auth.users`, because that would run before the person was added to a team. The way in is still the invitation, so sign-ups must stay off in Supabase |
| D32 | On 2026-12-27 the product owner asked that a row is held only for a fault in the data, never for a limit of the app. A label that the app does not know becomes a line of its own, `unmapped`: it is in the payout and in no sale, fee or refund. This replaces the hold rule of 2026-12-24 for labels |
| D33 | An unknown layout is matched by hand once and then remembered for that account. Only positions and our own field names are kept, never a header |
| D34 | A saved report can always be read again with "Replace / rebuild anyway". The member sees both readings first, nothing counts twice, and the earlier version stays. This replaces the refusal of identical reports in D22 |
| D35 | A held row can be accepted, edited or skipped in the preview or later. A typed amount is saved as a manual adjustment next to the one that was read, and never makes a balance check pass. This widens D21 |
| D36 | `01/02/2026` is read with the day first, as in the UAE, unless other dates of the file prove the opposite or the member says so. The preview says which way was used |
| D37 | The amount of an order row is the value of all its units before discounts: Noon's `Gross Order Value`. `Seller Discount` is kept apart and never taken off. `Unit Price` is read only if no column has the value of the row, and is then multiplied by the quantity. If only `Customer Paid` is there, it is the amount and the discount is not read. A remembered match of `Unit Price` as the amount is corrected |
| D38 | From the product owner's report of 2026-12-30: one drop of files can hold many reports. The browser reads each report with an upload of its own, shows them in one list and saves the ready ones together. An upload in the API still saves one report |
| D39 | A statement without a total of its own takes the one that Noon's statement of account states for it. The page says where a total is from |
| D40 | The month check compares saved reports when the page is opened. It changes no figure, and a deposit on a bank statement never confirms a payout for a member. A check without its report says "cannot be checked" |
| D41 | A row whose reference number, item and amount are saved already on another statement of the account is held as `duplicate_reference`. Only that row waits, a member can still accept it, and replacing a statement is no repeat. This narrows nothing of D34 |
| D42 | Files that name another seller number (`id_partner`) than the saved reports of the account need a yes from the member before they are saved |
| D43 | A list of product costs has no day. The first cost of a product applies to every sale, and a different one from the day it is saved |
| D44 | A negative amount on a delivered item is a partial refund, whatever its label. Noon's payments for lost and damaged stock, and corrections of them, are reimbursements, outside the contribution (D19) |
| D45 | The shipment number (`awb_nr`) is kept. It names no person, and it ties a fee for a whole shipment to its product |
| D46 | Asked for on 2026-12-31: any ISO 4217 currency with two decimals or none. A report has one currency, on its upload, and a member confirms it before anything is saved |
| D47 | Every page and export shows one currency. Nothing is converted and two currencies are never added, because no report states an exchange rate |
| D48 | A currency can be changed after saving. That changes the label of the whole report, no amount and no decision, and is in the audit log |
| D49 | Asked for on 2026-12-31: a saved report can be reset. Its rows stay as replaced ones and count nowhere. Decisions by hand on it are not carried over, which the page says first. Uploading the file again without a reset still keeps them (D20) |
| D50 | Asked for on 2026-12-31: an owner can clear the saved history of one account or the workspace. That deletes for good, after the numbers were shown and CLEAR was typed. The page reminds of the UAE record rules and offers the download of all records first |

## Days 1 to 30

**Foundation**
- [x] Day 1: monorepo and documents
- [x] Day 2: database migrations, composite keys, roles, RLS
- [x] Day 3: two-tenant isolation tests in CI
- [x] Day 4: FastAPI skeleton, settings, health check, error format (C5), money type (C4)
- [x] Day 5: sessions, membership check, transaction context, CSRF (C2, C6), and how
  owners and members are created

**Expenses end to end**
- [x] Day 6: expense create, list and update with idempotency, versions and history (C1, C11)
- [x] Day 7: soft delete, restore, reverse, scheduled rule
- [x] Day 8: frontend: idempotency key, version, CSRF header, sign-in, organization choice, VAT amount, and the new shape
  of the expense list (C13)
- [x] Day 9: contract tests between `frontend/lib/contract.ts` and the API
- [x] Day 10, code: Supabase Auth provider, member emails (D15), limits on sign-in, organizations closed to users (D14)
- [x] Day 10, GitHub: private repository, first CI run passed on 2026-12-23, and a manual workflow for the staging migrations
- [x] Day 10, deploy: Supabase is migrated and both services run on Render. **Check staging** passed 37 of 37 on 2026-12-24, and a
  visitor cannot fake `CLIENT_IP_HEADER`. Results in `STAGING_SETUP.md`. Staging takes invented data only until Gate S
- [ ] Before the first real seller: compare the headers and labels of real Amazon.ae and Noon exports with `backend/app/reports.py`.
  The nine questions are under "Open checks on a live export".
  The product owner made this a gate on 2026-12-24
- [x] A `Strict-Transport-Security` header on both addresses (Day 28)
- [x] An uptime monitor on `/health/cleanup`: the workflow **Monitor**, every three hours
- [x] A file left open on staging is gone after 24 hours. The one of 2026-12-24 12:03 UTC was no longer waiting at 12:36 the next day, and at
  13:15 `/health/cleanup` confirmed that no file of any organization was stored more than an hour past its limit
- [ ] Before production: `app.ledgerpulse.org` and `api.ledgerpulse.org` now belong to staging. Choose addresses for production, which
  shares nothing with staging
- [x] Before the first invited customer: a page to set and reset a password, invitations by email, and a list of team members in the app
  (`passwords.py`)
- [x] "Report an issue" at the bottom of every page of the app (`issues.py`), asked for on 2026-12-26

**Ingestion**
- [x] Day 11: upload contract (C12), streaming upload, limits
- [x] Day 12: Inspect in a sandboxed process, hostile-file tests
- [x] Day 13: Identify and Map for Amazon.ae, with the PII allowlist
- [x] Day 14: Identify and Map for Noon
- [x] Day 15: Validate and quarantine
- [x] Day 16: Preview, Confirm, Process, and holding unclear rows instead of ending an upload
- [x] Day 17: raw-file deletion after 24 hours, retries, a look through the bucket, and failure tests
- [x] Day 18: upload screen. It shows what was converted next to what is held for review, with the reasons

**Financial engine**
- [x] Day 19: Decimal core and VAT fields
- [x] Day 20: Family 1 balance tests, and the Analytics page
- [x] Day 21: Family 2 injection tests (`tests/backend/test_profit_errors.py`). 19 errors planted in the code itself were all caught too
- [x] Day 22: Rebuild from the same file, decisions about held rows by hand, manual adjustments, and the trail of both. See D20 and D21
- [x] Day 23: Overview and flags from real calculations, with decisions by hand and the Family 2 test of the missing COGS flag.
  32 errors planted in the code are all caught, five of them by tests that were added for them

**Screens and enrichment**
- [x] Day 24: Payouts and bank confirmation (`payouts.py`, migration 20). A confirmation belongs to an account and a payout number, so it
  survives a rebuild
- [x] Day 25: Fees and refunds (`fees.py`)
- [x] Day 26: Products and COGS (`products.py`), with the Family 2 test that removes a product cost
- [x] Public page `/welcome`, interest form (`leads.py`, migration 21) and contact drawer. Not part of the 30-day plan, asked for on
  2026-12-25. The sample on the page is a real reading of `public/sample-amazon-settlement.csv` by the app, which
  `tests/backend/test_public_sample.py` compares. 42 errors planted in the code of Days 24 to 26 and the form are all caught, eight of them
  by tests that were added for them
- [x] Search visibility, asked for on 2026-12-25: `/guides` with four guides, one list of public pages (`lib/seo.ts`) for the sitemap and
  the tests, structured data without invented prices or ratings, and no animation library on the public pages (309 KB instead of 471 KB).
  Facts about Noon, Amazon and VAT in the guides were checked against the linked pages on that day. Check them again when a guide changes,
  and set its `updated` date in `lib/guides.ts`
- [x] Day 27: exports with formula escaping (`exports.py`). Six CSV files for the range on screen, and for owners a ZIP file with every saved
  record, which is the export that D9 asks for when an account closes. The rows that count add up to Net Payout. 17 errors planted in the
  code are all caught, four of them by tests that were added for them
- [x] Many reports in one upload, asked for with a report and ten invented files on 2026-12-30 (D38 to D45). Its expected results are the first
  test in `tests/backend/test_noon_month.py`, and the live check uploads the same files. Migration 25
- [x] Every currency, asked for on 2026-12-31 (D46 to D48): found in the files, confirmed or asked for, changed later, and never mixed.
  `tests/backend/test_currencies.py`, `frontend/components/uploads/`, and `currencies` in the live check. Migration 26
- [x] Reset and Clear at the end of Uploads & Rebuild (D49, D50): `tests/backend/test_history.py`, `tests/db/test_clear_saved_history.py`, and
  `start_over` in the live check. Migration 27

**Release**
- [x] Day 28: security review, full CSP, load test (`SECURITY_REVIEW.md`)
- [x] Day 29: Gate S in staging. 11 technical lines passed
- [ ] Gate S, last line: the product owner's security reviewer signs off
- [x] Day 30: fixes, and the sign-off document `RELEASE_SIGN_OFF.md`
- [ ] Day 30, product owner: the production decision

Days 13 and 14 use the headers of a demo workbook that the product owner sent on 2026-12-24, and Noon's own help pages. None of them
has been compared with a real export yet.

## Open from the frontend audit

- [x] Duplicate saves after a lost reply (Day 6 and Day 8)
- [x] Advisor buttons lead to placeholder pages (Days 24 to 26)
- [x] Filters show on placeholder pages, and sample statuses never change (when the pages are built)

## Rules for every task

1. Do not regenerate working frontend files. `npm test` in `frontend/` must stay green.
2. A bug fix comes with a test that fails without it.
3. Update this file in the same change.
4. Do not claim in the UI what the backend does not enforce.
