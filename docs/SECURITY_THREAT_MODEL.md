# Security threat model

Design 3 and Gate S were approved on 2026-12-23 (D2). The database part of Design 3 is built in `database/migrations/`.

## What we protect

Seller sales, costs and payouts; member accounts; raw files, which may hold buyer PII; and the correctness of the
figures. The main threat is one tenant reading or changing another's data.

## Design 3: tenant isolation

Three layers. Layer 3 stops a query that forgets its tenant filter, and it stops a wrong organization id from the backend,
because the policies check membership themselves (D13). It still trusts `app.user_id`, so layer 1 must take the user id
from a validated session and nowhere else.

1. **Server-verified membership.** FastAPI validates the session, takes the user id from it, and checks
   `organization_members`. An organization id from the client is only a request to be checked, never a fact.
2. **Transaction-scoped context.** Every request that touches tenant data runs in one transaction that first sets the
   user and organization.
3. **Row-level security** under a role that cannot bypass it.

```sql
-- Illustration only
begin;
select set_config('app.user_id', :user_id, true);          -- true = this transaction only
select set_config('app.organization_id', :org_id, true);
-- queries
commit;

-- Policy, for USING and for WITH CHECK
organization_id = (
  select member.organization_id
  from app.organization_members as member
  where member.organization_id = nullif(current_setting('app.organization_id', true), '')::uuid
    and member.user_id = nullif(current_setting('app.user_id', true), '')::uuid
    and member.removed_at is null
)
```

Rules:

- The backend connects as `app_backend`: `login`, not the owner of any table, no `BYPASSRLS`, no superuser.
  Supabase's `postgres` role has [administrator privileges that include bypassing RLS](https://supabase.com/docs/guides/database/postgres/roles),
  so it is for migrations only. `service_role` and secret API keys bypass RLS as well.
- `FORCE ROW LEVEL SECURITY` applies policies to table owners. It does not restrict a role with `BYPASSRLS`, so the
  choice of role matters most.
- With no context set, the setting is null, no row matches and nothing is returned. This fails closed.
- Never use a session-level `SET` for the tenant. A pooled connection would carry it to the next request.
- Policies use the transaction settings, not `auth.uid()`, because the backend does not connect through Supabase's API.
- The `organization_members` policy depends on `app.user_id` alone, so membership can be checked before an
  organization is chosen.
- Avoid `SECURITY DEFINER` functions. Where one is needed, fix its `search_path` and test it as an attacker. There are nine:
  `member_role`, `create_organization` and `end_sessions_of_removed_member`, and five for the raw-file cleanup (migration 15). None takes
  a user or organization id, and the schema check fails if another appears. The five give back only ids, storage keys and counts of files
  that must be deleted. They reach no amount, name or report. The ninth, `clear_saved_history` (migration 27), deletes saved reports. It takes
  an account id at most, never a workspace, checks that the member is its owner, and is attacked in `tests/db/test_clear_saved_history.py`.
- The Supabase Data API must not expose the application schema. Revoke rights from `anon` and `authenticated`.
- The raw-file cleanup works for nobody, so it sees no row of any table. Any other background job takes the organization and the member who started it from the job record, and use the same transaction
  pattern. A job stops working if that member is removed.

**Connection mode.** Supabase recommends a [direct connection for persistent servers](https://supabase.com/docs/guides/database/connecting/connecting-to-postgres),
or the session pooler on IPv4-only networks. The pattern also works in transaction mode, but the shared pooler does
not support prepared statements there.

## Threats and controls

| Threat | Control |
| --- | --- |
| A changed id in a URL | RLS, plus a 404 that does not reveal whether the row exists |
| A child row linked to another tenant's parent | Composite foreign keys |
| A removed member keeps access | Membership checked on every request, not stored in the token |
| CSRF on cookie requests | See below |
| XSS | React escaping, no `dangerouslySetInnerHTML`, internal links only. A content security policy that allows only the scripts of our own build, each inline one by its hash (`frontend/scripts/page-csp.mjs`) |
| Hostile upload | See below |
| Formula in an export | See below |
| Duplicate or replayed save | `idempotency_key` with a request hash |
| Lost update | Version check on edits |
| Secret leak | Server-only secrets, scan of the built frontend and of the repository |
| Buyer PII in logs | No cell values or request bodies in logs. An unexpected error is logged without its message, which can quote a row |
| Password guessing | Limits per email and address, per address, and per email (`backend/README.md`), plus those of Supabase. Kept in memory, so the API must run as one process until they move to a shared store |
| Locking someone out on purpose | 50 wrong attempts from many addresses block one email for up to 15 minutes. Accepted, because no limit at all is worse |
| Overload by uploads | Limits on size, number, time and files at once, listed in `SYSTEM_ARCHITECTURE.md` |
| Overload by exports | 60 files an hour for each member, 120 for each organization and 6 ZIP files, two files prepared at the same time, and at most 500,000 rows in a file. Each file is written to the end before it is sent, so a slow download holds no database connection |
| The raw-file bucket is made public by mistake | Checked before every file. The API then stores nothing |
| A raw file is forgotten | The cleanup deletes it after 24 hours, looks through the bucket itself, and `/health/cleanup` reports a delay |
| Someone creates their own organization | No API address does it. `backend/app/admin.py` needs access to the server |
| Checking who has an account | Sign-in and the password link never tell. The link is made after the answer, so its time does not tell either. An owner can learn it when adding a member, and owners are known customers |
| Stolen cookie or lost laptop | Sign-out ends the session on the server, and `logout-everywhere` or a new password ends all of the user's sessions |
| A stolen or guessed password link | See "Password links" |
| A role check is forgotten | `CurrentMember` refuses every change by a viewer, and so does the database |
| Compromised dependency | Lockfiles and `npm ci`. Known holes stop CI, and a workflow looks for new ones in npm and Python packages every Monday |

## CSRF for cookie mutations

The frontend sends cookies with every request, so every POST, PUT and DELETE needs all of these:

1. Session cookie: `HttpOnly`, `Secure`, `SameSite=Lax` or stricter, host-only. The app and API must share a site.
2. A CSRF token in a custom header, tied to the session. OWASP describes the
   [signed double-submit cookie](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)
   for stateless apps and advises against the unsigned version.
3. `Origin` must match an exact allowlist. A missing or `null` origin is always refused. This covers sign-in too, which has
   no session and so no token.
4. JSON content type only. The one address that takes files needs `application/octet-stream`, which a form cannot send either. CORS lists exact origins and never `*` with credentials.
5. GET never changes anything.

Built in `backend/app/request_guard.py` (3 and 4) and `backend/app/sessions.py` (1 and 2). The token is an HMAC of the session
token under `CSRF_SECRET`, so it is signed and works for one session only. The frontend gets it from sign-in and from
`GET /v1/auth/me`. Changing `SESSION_SECRET` or `CSRF_SECRET` signs everyone out.

## Upload and ZIP-bomb limits

`.xlsx` files are ZIP archives, so these limits cover them too. The file size was approved by name (D7).
The other numbers are defaults to confirm with real sample files.

All of these are built (Days 11 and 12). They are checked again with real sample files before Gate S.

| Limit | Value |
| --- | --- |
| File size | 20 MB, enforced while streaming, not from `Content-Length` |
| Files per batch | 10 |
| Total uncompressed size | 200 MB, counted while decompressing, not read from the header |
| Compression ratio | 100 to 1 for each part over 1 MB |
| Sheets | 20 |
| Archive entries | 1,000, with no nested archives |
| Rows and columns | 500,000 and 200 |
| Cell length | 32,767 characters |
| Parse time and memory | 60 seconds for all files of an upload, and 256 MB, in a separate process |

The process that opens a file (`backend/app/inspect_worker.py`) gets no environment, so it holds no secret. Before it reads the file it
gives up its rights through seccomp: it cannot open files, use the network, or start or signal another process. Its answer is
checked like any other outside input. A CSV file is read as UTF-8 or UTF-16. Any other letter becomes a replacement mark, because guessing
an encoding could change names and signs without anyone noticing. What has such a mark is not used as a number or a code.

Also: go by the content and not by the extension, and accept only text tables and `.xlsx`. Reject macros, encryption and paths containing `..`.
Links to other workbooks are never followed and embedded files never opened, so they are noted and do not stop a file (D22). Parse XML with external entities turned off. Never evaluate formulas. Never use the
uploaded file name as a path.

## CSV formula escaping

Applies to every export, including one of quarantined lines.

- Dangerous first characters, [per OWASP](https://community.owasp.org/attacks/CSV_Injection): `=`, `+`, `-`, `@`, tab,
  carriage return, line feed, and the full-width forms of the four symbols.
- For **text** cells that start with one: put a single quote in front, wrap in double quotes and double any quotes
  inside. Check after leading spaces as well.
- For **amount** cells: do not escape. A negative amount such as `-12.50` starts with `-` and must stay a number. It is
  safe because it is written from a `Decimal`, never from user text.
- OWASP warns that no method is safe in every spreadsheet program, and that Excel can drop the protection when a file is
  saved again.

## The public interest form

The only endpoint that writes without a sign-in. A stolen `app_backend` connection can add leads and read none of them.

- Needs the app's own origin, and a JSON body within the usual limit.
- 5 messages an hour from one address, and 5 an hour that give one email address. 60 a day for all, because Resend's free plan takes 100
  emails a day, shared with issue reports (15) and account links (20). The database stops at 500 a day whatever the API does. A hidden field drops simple bots.
- Refused, with what to change: a link or HTML in the name, HTML or link codes in the message, more than 2 links.
- Only suspected (`lead_filter.py`): throwaway mailboxes, rude words, names without letters, one character repeated. These are still saved
  and emailed, as "Message to check from the website", because losing a real seller is worse. 10 a day, so they leave room for real ones.
- The counts are in memory, like the sign-in limits, and start again with each deploy.
- The answer is the same for a new, repeated or dropped message that was emailed. An error names the status code of the email service,
  and never an address.
- The notice by email is plain text, and warns that a stranger typed it.

## Password links

`backend/app/passwords.py`. The same link serves someone who forgot a password and someone who was invited.

- Supabase Auth makes and checks the token. It works once and expires, after one hour unless the project says otherwise.
- The token stands behind the `#` of the address, so no server or log on the way sees it. The page takes it out of the address bar at once.
- Opening the link uses nothing up. Only a saved password does, so a mail program that opens links in advance does no harm.
- Links from Supabase's own emails end in an access token, which the page takes too. It counts only if Supabase accepts it and it came from a
  link: one from a sign-in with a password cannot change that password. It is ended once it was used.
- A saved password signs this browser in. So whoever opens a link that a stranger made for the stranger's own account ends up in that
  account, which has nothing of theirs in it. The link has to be opened and a password typed for that.
- The address in the email is the first entry of `ALLOWED_ORIGINS`, never something from the request.
- A new password needs 12 characters and ends every session of the person, who also gets an email about it.
- Each hour: 5 requests from one address, 3 for one email, 10 tries of a token from one address, and 10 invitations by one organization.
  20 of these emails go out a day.
- An invitation shows the name of the workspace, in plain text. Only an owner can send one, or send a new link to a member who never used one.
- An account without a workspace gets an empty one at its first sign-in, and is the owner of that one only. It is made by
  `app.create_organization`, which takes the person from the checked session and no id from outside. Row-level security treats it like every
  other. A lock lets only one be made when two sign-ins meet. Its name says nothing about the person.
- So everyone with an account can store files. Sign-ups must stay off in Supabase, or strangers can too. They would still see nothing of others.

## Issue reports

"Report an issue" at the bottom of every page in the app sends an email to the product owner. It is the one place where a person could
paste a customer's details into free text, so:

- Only signed-in members, with the CSRF token. No attachment, and any field that is not on the list is refused.
- The facts about the browser are the path without its query, the version, the window size and the time. The server checks the shape of
  each, so none can carry a name or an order number.
- Email addresses, links, account numbers, runs of 7 or more digits and pasted table rows are replaced in the browser, where the person sees
  the result before sending, and again on the server. There is no way to switch it off. `tests/fixtures/redaction.json` holds the cases
  that both sides must pass. A name in a sentence cannot be recognised, so the form asks people to leave names out.
- The sign-in address is added only when the person ticks the box, as the address to reply to.
- No copy is saved and the text is never logged. An audit event holds the reference, the kind and the page.

## Gate S

No production seller data until every line passes in staging, with evidence. The evidence of 2026-12-26 is in `SECURITY_REVIEW.md`.
**Not passed yet:** the last line is open.

- [x] Two-tenant test on every table and endpoint: read, insert, update, delete and link across tenants all fail
- [x] The same test with the application's own checks turned off, so RLS alone must hold
- [x] `app_backend` shown to have no bypass, no ownership and no rights outside its schema
- [x] No tenant context returns no rows, and pooled connections never leak context under load
- [x] The Data API with a publishable key reaches nothing
- [x] Raw-file deletion proven in every case in `PRIVACY_POLICY_TECHNICAL.md`
- [x] No buyer PII in the database, logs or error reports after a synthetic file containing PII
- [x] CSRF, upload-limit and CSV tests pass
- [x] No secret in the built frontend or repository
- [x] Both financial test families pass
- [x] A backup restore was rehearsed
- [ ] The product owner's security reviewer signed off
