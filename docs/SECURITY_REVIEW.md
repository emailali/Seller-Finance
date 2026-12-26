# Security review and Gate S evidence

Days 28 and 29, done on 2026-12-26 (UTC) by Claude, which also wrote the code. **It does not replace the product owner's own security reviewer,
whose sign-off is the last open line of Gate S.** The rules that were checked are in `SECURITY_THREAT_MODEL.md`.

## Result

No open finding of high or medium severity. Every technical line of Gate S passes. Gate S itself is **not passed** until the reviewer signs.

## Found and fixed on Day 28

| Finding | Severity | Fix |
| --- | --- | --- |
| The content security policy had no rule for scripts, so it would not have stopped an injected one | Medium | Only scripts of our own build run, each inline one by its hash (`frontend/scripts/page-csp.mjs`). The build fails without it |
| One stored file with an unexpected name could stop the cleanup of all others | Medium | It is reported and skipped, and the others are deleted (`cleanup.py`) |
| No `Strict-Transport-Security` header | Low | One year, on the app, the public pages and the API |
| Leads could use up the 100 emails a day that Resend's free plan sends | Low | Shares: 60 for leads, 15 for issue reports, 20 for account links |
| CI did not build the app as Render does, and looked for no keys | Low | It now builds, runs the linter, stops on known holes in npm packages, and looks for keys in the code and in what a browser gets |

## What was looked at

- **Every SQL statement** that is put together from parts: all parts are constants in the code. Values always go as parameters.
- **Bandit** on the backend: nothing of high severity. **`npm audit`** and **`pip-audit`**: no known holes. The last two now run every Monday.
- **Keys:** the repository, its whole history (899 versions of files at the time) and the built frontend hold none.
- **Password links** against a real Supabase Auth server (v2.189.0): invitation, single use, recovery and weak passwords.
- **Load**, on the live staging service from GitHub with 20 clients at once for a minute: 1,210 answers, none failed, 95% within 1.2 s, and every
  answer belonged to the organization that asked. Locally with 60 clients: none failed, 95% within 0.62 s.
- **A large report**, locally: 60,001 rows are checked, shown and saved in 11, 13 and 15 seconds. The API needed 227 MB at most.

## Gate S, line by line

"Suite" means that CI repeats it on every push. The workflow **Gate S on staging** repeats the database part on the hosted database.

| Line | State | Evidence |
| --- | --- | --- |
| Two shops, every table and endpoint | Passed | Suite: `tests/db/test_tenant_isolation.py` on all 22 tables, and `test_gate_s.py::test_one_shop_reaches_nothing_of_another` on every address of the API. A new address fails the test until it is added. Live: **Check staging** with two organizations |
| The same with the app's own checks off | Passed | Suite: `test_gate_s.py::test_the_database_alone_keeps_them_apart`. The API believes that the attacker owns the other shop, and still nothing comes out or changes |
| `app_backend` has no bypass, no ownership, no rights elsewhere | Passed | Live: `migrate.sh verify` and `database/checks/gate_s.sql` |
| No context, no rows. No leak under load | Passed | Suite: `test_no_context_returns_no_rows`, `test_context_does_not_leak_to_the_next_transaction`. On the restored copy of staging: no table shows a row. Live: the load test above |
| The Data API reaches nothing | Passed | Live: `gate_s.sql`. A publishable key becomes the role `anon`, which cannot enter our schemas and is refused when it tries. `public` is empty, no bucket is public. Not tried from outside with a key, because no key was given to this work |
| Raw files are deleted in every case | Passed | Suite: `test_cleanup.py`, one test for each case in `PRIVACY_POLICY_TECHNICAL.md`. Live: a file left open on 2026-12-24 was gone 24 hours later. **Monitor** asks every three hours |
| No buyer data in the database, logs or errors | Passed | Suite: `test_gate_s.py::test_buyer_data_is_kept_nowhere` sends a file full of invented buyer data through every stage, then searches every table, the log, all answers and the export |
| CSRF, upload limits, CSV | Passed | Suite: `test_auth.py`, `test_uploads.py`, `test_inspection.py`, `test_exports.py`. Live: **Check staging** |
| No secret in the frontend or repository | Passed | Suite: `tests/security/find_secrets.py`. The history was searched once, on 2026-12-26 |
| Both financial test families | Passed | Suite: `test_balance.py`, `test_engine.py`, `test_profit_errors.py` |
| A restore was rehearsed | Passed | Live: `database/rehearse_restore.sh` on staging. 24 tables, same counts and checksums, restored in 2 seconds. CI repeats it with test rows |
| The product owner's security reviewer signed off | **Open** | See `RELEASE_SIGN_OFF.md` |

The tests were tested too: with row-level security off for expenses, or a buyer's city mapped to a kept field, the gate tests fail.

## Accepted for now

| Risk | Why, and when it must change |
| --- | --- |
| Limits on sign-in, links, leads and exports are kept in memory | Right for one process. They must move to a shared store before a second one, and they start again with each deploy |
| The API holds Supabase's secret key, which bypasses row-level security | Needed to check passwords and store raw files. It is in Render only, and the code reaches no table through it |
| No second factor at sign-in | Passwords need 12 characters, guessing is limited and sessions end after 12 hours. Worth adding before many customers |
| Styles may be inline in the content security policy | React and the charts write them. Scripts, requests and forms are limited |
| Uploaded files are not scanned for viruses | They are read in a process without rights and deleted. Nobody can download one |
| The database is in Frankfurt | Staging only. Where real seller data may be kept needs its own decision, with legal advice for the UAE |
