# Backend

FastAPI service for Python 3.12 or later. It has sign-in, organizations, members, expenses and file uploads.
Uploaded files are opened and described, but no figures are read from them yet, and there are no reports.

| File | Holds |
| --- | --- |
| `app/main.py` | Builds the app |
| `app/settings.py` | Settings from environment variables. Stops the start if one is missing or unsafe |
| `app/database.py` | Connection pool, `tenant_transaction` and `user_transaction` |
| `app/money.py` | `Money`, `MoneyInput` and `money_context` |
| `app/errors.py` | `AppError` and the `{"detail": "..."}` error format |
| `app/health.py` | `/health` and `/ready` |
| `app/request_guard.py` | `Origin` and content-type checks on every change |
| `app/sessions.py` | Sessions, CSRF token, and the `CurrentSession`, `CurrentMember` and `CurrentOwner` guards |
| `app/identity.py` | Supabase Auth: passwords, finding a person, member emails. Also a stand-in for local work |
| `app/sign_in_limits.py` | Limits on password guessing |
| `app/passwords.py` | Links to choose a password, and invitations |
| `app/admin.py` | The command that creates an organization |
| `app/auth.py`, `app/organizations.py`, `app/expenses.py`, `app/uploads.py` | Endpoints |
| `app/inspection.py`, `app/inspect_worker.py` | Open an uploaded file in a locked-down process |
| `app/identification.py`, `app/reports.py` | Recognise a report by its headers, and the list of columns that are kept |
| `app/marketplace_accounts.py` | The seller accounts that uploads belong to |
| `app/raw_files.py` | Where uploaded files wait: a private Supabase bucket, or a local folder |
| `app/requests.py` | What every request body has in common |
| `app/balance.py` | The balance tests, and reading back what Confirm saved |
| `app/analytics.py` | The figures of the Analytics page |
| `app/audit.py` | Writes to `audit_events` |

## Run it

```bash
cd backend
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
cp .env.example .env                              # then fill it in
uvicorn app.main:create_app --factory --reload
```

`DATABASE_URL` must use `app_backend`. To create the database and give that role a password, see `database/README.md`.
The API description is at `/docs` in development and is off everywhere else.

To sign in locally, set `DEV_LOGIN_PASSWORD`. Any email then works with that password. Open the app as `localhost`, not
`127.0.0.1`. The cookie is `Secure`, which Chrome and Firefox accept on `http://localhost` and Safari does not.

To use real accounts instead, leave it empty and set `SUPABASE_URL` and `SUPABASE_SECRET_KEY`. Staging and production always
need those two.

## Create an organization

Someone with an account and no organization gets an empty one called "My workspace" at their first sign-in, as its owner (D31). Being added
under Team members makes a person a member at once, so whoever was invited by a team gets none of their own.

To prepare one with a name for a customer, run this where the settings of the API are set:

```bash
python -m app.admin create-organization --name "Example Trading" --owner-email owner@example.com
```

It shows the environment and asks before it creates anything. An organization cannot be deleted afterwards. Add `--yes` to skip
the question. If the owner has no other organization, it opens at their next sign-in.

An owner without an account gets one, and an email with a link to choose a password. That needs `RESEND_API_KEY` and `LEADS_TO`.
Without them, create the user in Supabase first.

## Sign-in

- **Limits**, all within 15 minutes: 5 attempts for one email from one address, 30 from one address, and 50 for one email. The
  next one gets 429 and `Retry-After`. Successful sign-ins and outages do not count.
- **One process only.** The counts are in memory, so they start again with the process, and a second process would keep its own.
  Move them to a shared store before running more than one.
- **Address of the visitor:** behind a proxy, set `CLIENT_IP_HEADER` to a header that the proxy overwrites. Without it, everyone
  shares the address of the proxy and its limit.
- **Supabase answers** that are not a clear yes or no become 503, never "wrong password". The log gets the error code only.
- **Blocking a user in Supabase** stops new sign-ins but not a session that is already open. Remove the member to end it at once.

## Endpoints

| Endpoint | Who | Does |
| --- | --- | --- |
| `POST /v1/auth/login` | Anyone | Takes `email` and `password`. Sets the cookie and returns the same as `me` |
| `POST /v1/auth/password-link` | Anyone | Takes `email`, and emails a link to choose a password if it has an account. Always answers 202 |
| `POST /v1/auth/password` | Anyone with a link | Takes `token` and `password`, ends every other session of the person and signs this browser in. 410 if the link is used or old |
| `GET /v1/auth/me` | Signed in | `user`, `organizations` with roles, `active_organization_id`, `csrf_token` |
| `PUT /v1/auth/organization` | Signed in | Takes `organization_id`. The session works there from now on |
| `POST /v1/auth/logout` | Signed in | Ends this session |
| `POST /v1/auth/logout-everywhere` | Signed in | Ends every session of the user |
| `GET /v1/members` | Member | Active members with their current `email`, or `null` if Supabase does not answer |
| `POST /v1/members` | Owner | Takes `email` and `role`. Someone without an account gets one and an invitation by email, and everyone else a notice |
| `POST /v1/members/{user_id}/invitation` | Owner | Emails a new link to a member who has not chosen a password yet |
| `PUT /v1/organization` | Owner | Takes `name`, and renames the organization |
| `POST /v1/auth/organization` | Signed in | Opens an empty organization for someone who has none left. Changes nothing for everyone else |
| `DELETE /v1/members/{user_id}` | Owner | Removes the person at once |
| `GET /v1/expenses` | Member | `expenses`, newest first, and `totals`. Takes optional `from` and `to` dates |
| `POST /v1/expenses` | Owner, accountant | Creates an entry. Needs an `Idempotency-Key` header |
| `PUT /v1/expenses/{id}` | Owner, accountant | Changes an entry. Needs the `version` that was read |
| `DELETE /v1/expenses/{id}` | Owner, accountant | Hides an entry and keeps it with its history. Answers 204 |
| `POST /v1/expenses/{id}/restore` | Owner, accountant | Brings a deleted entry back as it was |
| `POST /v1/expenses/{id}/reverse` | Owner, accountant | Adds an entry that cancels this one. Needs an `Idempotency-Key` header. Takes an optional `date` |
| `GET /v1/uploads` | Member | `uploads`, open ones first and at most 50, and `limits` |
| `GET /v1/uploads/{id}` | Member | One upload with its files |
| `POST /v1/uploads` | Owner, accountant | Starts an upload |
| `POST /v1/uploads/{id}/files?file_type=csv` | Owner, accountant | Adds one file, `csv` or `xlsx`. The body is the file itself |
| `POST /v1/uploads/{id}/inspect` | Owner, accountant | Opens every file and describes its tables. One bad file ends the upload |
| `POST /v1/uploads/{id}/identify` | Owner, accountant | Finds the report. Body: `{"marketplace_account_id", "report_type"}`, the second only if the files hold several |
| `POST /v1/uploads/{id}/map` | Owner, accountant | Accepts the columns that Identify showed. All others are dropped |
| `POST /v1/uploads/{id}/validate` | Owner, accountant | Reads every row, runs the balance tests, and shows what is converted and what is held for review. Stores no row |
| `POST /v1/uploads/{id}/preview` | Owner, accountant | Shows what would be saved and replaced, with a fingerprint |
| `POST /v1/uploads/{id}/confirm` | Owner, accountant | Saves exactly that preview, once. Needs an `Idempotency-Key` header |
| `GET /v1/uploads/{id}/result` | Member | What was saved and what is held |
| `GET /v1/analytics?from&to&marketplace` | Member | Sales, payout, fees, VAT and held rows of the saved statements, with the state of every check |
| `GET`, `POST /v1/marketplace-accounts` | Any member, owner or accountant | The marketplace accounts of the organization |
| `POST /v1/uploads/{id}/cancel` | Owner, accountant | Ends the upload and deletes its raw files |

Every change needs three things: an allowed `Origin`, JSON if there is a body (or a file, at the one address that takes files),
and the `X-CSRF-Token` header. Sign-in needs
the first two. A person with one organization goes straight to it, and with several has to choose.

### Expenses

- **Totals:** `actual_operating_total` and `actual_excluded_inventory_total` cover `from` to `to`, both inclusive, or every date
  without them. `upcoming_operating_total` and `upcoming_excluded_inventory_total` always cover every scheduled entry. The
  list itself is never narrowed.
- **Retries:** use one `Idempotency-Key` per entry (8 to 200 letters, digits or `_.:-`) and send it again on each retry. The
  first save answers 201. A retry answers 200 with the entry as it is now. The same key with other details answers 409.
- **Updates** replace `amount`, `description`, `date` and `category`. `treatment`, `vat_amount` and `note` keep their saved
  value when they are left out. Send `"vat_amount": null` to clear it.
- **Delete and restore** are safe to repeat: the second request changes nothing and adds no history.
- **Reversals** copy the treatment and category, and negate the amount and VAT. The date is today in the UAE unless the request
  gives one from the date of the entry up to today. The reversal of a scheduled entry always takes the entry's own date.
- **Locks:** an entry with a live reversal cannot be edited, deleted or reversed again. A deleted reversal can only come back
  while it still cancels the original exactly and the original has no other reversal.
- **Lock order:** to lock a reversal and its original, lock the reversal first, as the database triggers do. The other
  order can deadlock.

### Uploads

The full contract is in `docs/SYSTEM_ARCHITECTURE.md`.

- **Store:** with `SUPABASE_URL` set, files go to the private bucket `raw-uploads`, which the API makes on first use. Before each file
  it checks that the bucket is private and keeps no versions, and refuses the file otherwise. Without Supabase, files go to a
  folder for temporary files on this computer.
- **Order:** a file has a row before it is stored. A row gets `raw_deleted_at` only after the store confirms the deletion. A file is
  stored only while its upload is locked and open, so cancelling never leaves one behind.
- **While it arrives,** the file is in a temporary file without a name, which disappears with the process.
- **One process only:** the limit on files at the same time is in memory, like the sign-in limits.
- **Deletion:** a file is deleted when its upload is cancelled, refused or saved, and at the latest after `RAW_FILE_MAX_AGE_HOURS`.
  `app/cleanup.py` runs in a thread of the API every 5 minutes and tries failed deletions again. `GET /health/cleanup` answers 503 if
  it is late. The rules are in `docs/PRIVACY_POLICY_TECHNICAL.md`.
- **Opening a file** happens in `inspect_worker.py`, a process with no environment, network, files or other programs, 256 MB of
  memory and 60 seconds. That needs seccomp, a Linux feature. If the server does not have it, the API answers 503 and opens nothing.
  On a Mac or Windows computer in development, the process runs without these limits.
- **A new report** goes in `reports.py`. Any column that is not listed there is dropped, so never list one that can hold buyer data.
- **One at a time:** an inspection can take a processor for a minute, so the API runs one at once.

| Status | Meaning |
| --- | --- |
| 401 | Not signed in, or the session ended |
| 403 | Wrong origin, old CSRF token, or the role does not allow it |
| 404 | Not found, deleted, or in another organization |
| 409 | No organization chosen yet, or the change conflicts with the current state |
| 408 | A file arrived too slowly |
| 413 | A file over 20 MB |
| 415 | Not JSON, or not a plain file at the address for files |
| 422 | A value or a file that is not valid |
| 429 | Too many sign-in attempts, or files at the same time |
| 503 | Supabase Auth, the file store or the database did not answer |

## Rules for new endpoints

- **Who may call it:** take `CurrentMember`, or `CurrentOwner` for owner-only work. They check the session, the CSRF token, the
  membership and the role, and refuse every change by a viewer. A test fails if an endpoint has no guard.

- **Money:** use `Money` in responses and `MoneyInput` in requests. Calculate inside `with money_context():` and do not
  round until the end.
- **Tenant data:** open it with `with member.transaction() as connection:`. Never take a user or organization id from the
  request.
- **Expected problems:** raise `AppError("A sentence for the person.", status)`. Anything else becomes a 500 with a
  reference number, and the log gets the location and type of the error but not its message, which may hold private data.
- Write endpoints that use the database with `def`, not `async def`, because the pool is synchronous. `add_file` is the exception,
  because it reads the body as it arrives. It uses the database in a worker thread.
