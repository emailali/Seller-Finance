# Environment variables

Names and rules only. Never put a real value in this file.

## Rules

1. Staging and production are separate Supabase projects with separate keys, databases, storage and domains. Nothing is
   shared.
2. Anything that starts with `NEXT_PUBLIC_` is written into the browser bundle at build time and is public. No secret may
   have that prefix.
3. Because of that, staging and production need **separate frontend builds**. A staging build cannot be promoted.
4. Server secrets live in the host's secret store. Local ones live in an untracked `.env` file.
5. The backend refuses to start if a required variable is missing or unsafe, and names the variable without its value.
   It does **not** yet check that `APP_ENV` matches its database. That is needed before production.
6. Production secrets are never used on a laptop, in CI tests or in staging.

## Frontend (exist today)

| Variable | Development | Staging | Production |
| --- | --- | --- | --- |
| `NEXT_PUBLIC_API_BASE_URL` | Empty for sample data | Staging API | Production API |
| `NEXT_PUBLIC_USE_SAMPLE_DATA` | Not needed | `true` only for a demo without a backend | **Never set** |
| `NEXT_PUBLIC_CONTACT_EMAIL` | Empty | Optional | Optional |
| `NEXT_PUBLIC_SITE_URL` | `http://localhost:3000` | Empty means `https://ledgerpulse.org` | Address of the public pages |
| `NEXT_PUBLIC_APP_URL` | `http://localhost:3000` | Empty means `https://app.ledgerpulse.org` | Address of the app |

`NEXT_PUBLIC_SITE_URL` moves canonical links, the sitemap, `robots.txt`, preview images and structured data. Together with
`NEXT_PUBLIC_APP_URL` it also sets the redirects between the two, at build time. With the same address in both, nothing is redirected and
the public page is at `/welcome`. The API needs the same public address in `PUBLIC_SITE_ORIGIN`.

`NEXT_PUBLIC_CONTACT_EMAIL` is shown to everyone who opens the site, so it must be an alias such as `hello@` on the product's own
domain. Addresses at Gmail, Outlook and other personal providers are ignored. Without it the interest form works, and only the
"copy address" and "open mail app" buttons are missing.

A production build with neither variable stops with an error. If the URL is set, it wins. CI must also fail a production
deploy that sets `NEXT_PUBLIC_USE_SAMPLE_DATA`.

## Backend (server-only)

Read by `backend/app/settings.py`. *Required* means in staging and production. Development needs only `APP_ENV`.

| Variable | Purpose | Required | Secret |
| --- | --- | --- | --- |
| `APP_ENV` | `development`, `staging` or `production`. Never guessed, so it is required everywhere | Always | No |
| `DATABASE_URL` | Must connect as `app_backend`, with `sslmode` set to `require` or stricter outside development | Yes | **Yes** |
| `SESSION_SECRET` | Protects the session. At least 32 characters | Yes | **Yes** |
| `CSRF_SECRET` | Signs CSRF tokens. At least 32 characters, and different from the session secret | Yes | **Yes** |
| `ALLOWED_ORIGINS` | Exact frontend origins, separated by commas. `https` only outside development. The first one is the address in links that are emailed | Yes | No |
| `PUBLIC_SITE_ORIGIN` | Origin of the public pages. It may send the interest form, without a cookie, and nothing else. Default `https://ledgerpulse.org` | No | No |
| `SESSION_HOURS` | How long a sign-in lasts, 1 to 168. Default 12 | No | No |
| `DEV_LOGIN_PASSWORD` | Lets any email sign in with this password. Refused outside development and together with `SUPABASE_URL` | No | **Yes** |
| `RAW_FILE_MAX_AGE_HOURS` | How long an uploaded file may wait, 1 to 24. Default 24. A change is for new files only | No | No |
| `SUPABASE_URL` | Project address alone, such as `https://abc.supabase.co` | Yes | No |
| `SUPABASE_SECRET_KEY` | Checks passwords, finds people and reads member emails. Must start with `sb_secret_`. Bypasses RLS | Yes | **Yes** |
| `CLIENT_IP_HEADER` | Header in which the proxy names the visitor, for the sign-in limits. `X-Forwarded-For` is refused, because visitors can write it themselves | Yes | No |
| `RESEND_API_KEY` | Sends all email through [Resend](https://resend.com/docs/api-reference/emails/send-email): leads, issue reports, invitations and password links. Goes together with `LEADS_TO`. Without both, each of them shows an error | For email | **Yes** |
| `LEADS_TO` | Who gets leads and issue reports. It is never shown on a page or written to a log | No | Private |
| `LEADS_FROM` | Sender of every email. The default is Resend's test sender, which only reaches the address of the Resend account itself | No | No |

Supabase is [replacing `anon` and `service_role` keys](https://supabase.com/docs/guides/api/api-keys) with publishable and
secret keys and plans to deprecate the old ones in early 2027, so new work uses the new kind. The frontend needs neither,
because it never talks to Supabase.

## Migrations (CI only)

| Variable | Purpose | Secret |
| --- | --- | --- |
| `MIGRATION_DATABASE_URL` | Owner role that changes the schema and bypasses RLS | **Yes** |

It is never given to the running backend, which refuses to start with it outside development. Production migrations need a manual approval.

## Not used in v1

No Stripe, Amazon SP-API, Amazon Ads API or Noon API variable may exist in any environment.
