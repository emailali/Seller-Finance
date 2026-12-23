# Backend

FastAPI service for Python 3.12 or later. It has sign-in, organizations, members and expenses. There are no
reports yet.

| File | Holds |
| --- | --- |
| `app/main.py` | Builds the app |
| `app/settings.py` | Settings from environment variables. Stops the start if one is missing or unsafe |
| `app/database.py` | Connection pool, `tenant_transaction` and `user_transaction` |
| `app/money.py` | `Money`, `MoneyInput` and `money_context` |
| `app/errors.py` | `AppError` and the `{"detail": "..."}` error format |
| `app/health.py` | `/health` and `/ready` |
| `app/request_guard.py` | `Origin` and JSON checks on every change |
| `app/sessions.py` | Sessions, CSRF token, and the `CurrentSession`, `CurrentMember` and `CurrentOwner` guards |
| `app/identity.py` | Supabase Auth: passwords, finding a person, member emails. Also a stand-in for local work |
| `app/sign_in_limits.py` | Limits on password guessing |
| `app/admin.py` | The command that creates an organization |
| `app/auth.py`, `app/organizations.py`, `app/expenses.py` | Endpoints |
| `app/requests.py` | What every request body has in common |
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

No API address does this (D14). Create the user in Supabase first, then run this where the settings of the API are set:

```bash
python -m app.admin create-organization --name "Example Trading" --owner-email owner@example.com
```

It shows the environment and asks before it creates anything. An organization cannot be deleted afterwards. Add `--yes` to skip
the question. If the owner has no other organization, it opens at their next sign-in.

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
| `GET /v1/auth/me` | Signed in | `user`, `organizations` with roles, `active_organization_id`, `csrf_token` |
| `PUT /v1/auth/organization` | Signed in | Takes `organization_id`. The session works there from now on |
| `POST /v1/auth/logout` | Signed in | Ends this session |
| `POST /v1/auth/logout-everywhere` | Signed in | Ends every session of the user |
| `GET /v1/members` | Member | Active members with their current `email`, or `null` if Supabase does not answer |
| `POST /v1/members` | Owner | Takes `email` and `role`. Answers 404 if nobody has an account with this email |
| `DELETE /v1/members/{user_id}` | Owner | Removes the person at once |
| `GET /v1/expenses` | Member | `expenses`, newest first, and `totals`. Takes optional `from` and `to` dates |
| `POST /v1/expenses` | Owner, accountant | Creates an entry. Needs an `Idempotency-Key` header |
| `PUT /v1/expenses/{id}` | Owner, accountant | Changes an entry. Needs the `version` that was read |
| `DELETE /v1/expenses/{id}` | Owner, accountant | Hides an entry and keeps it with its history. Answers 204 |
| `POST /v1/expenses/{id}/restore` | Owner, accountant | Brings a deleted entry back as it was |
| `POST /v1/expenses/{id}/reverse` | Owner, accountant | Adds an entry that cancels this one. Needs an `Idempotency-Key` header. Takes an optional `date` |

Every change needs three things: an allowed `Origin`, JSON if there is a body, and the `X-CSRF-Token` header. Sign-in needs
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

| Status | Meaning |
| --- | --- |
| 401 | Not signed in, or the session ended |
| 403 | Wrong origin, old CSRF token, or the role does not allow it |
| 404 | Not found, deleted, or in another organization |
| 409 | No organization chosen yet, or the change conflicts with the current state |
| 415 | Not JSON |
| 429 | Too many sign-in attempts |
| 503 | Supabase Auth or the database did not answer |

## Rules for new endpoints

- **Who may call it:** take `CurrentMember`, or `CurrentOwner` for owner-only work. They check the session, the CSRF token, the
  membership and the role, and refuse every change by a viewer. A test fails if an endpoint has no guard.

- **Money:** use `Money` in responses and `MoneyInput` in requests. Calculate inside `with money_context():` and do not
  round until the end.
- **Tenant data:** open it with `with member.transaction() as connection:`. Never take a user or organization id from the
  request.
- **Expected problems:** raise `AppError("A sentence for the person.", status)`. Anything else becomes a 500 with a
  reference number, and the log gets the location and type of the error but not its message, which may hold private data.
- Write endpoints that use the database with `def`, not `async def`, because the pool is synchronous.
