# Staging setup (Day 10)

What the owner prepares, and what the build does with it. Facts about other services were checked on 2026-12-23.
Staging holds **synthetic data only**. No real seller file may be uploaded before Gate S passes.

Never put a password or key in a chat, an issue or a file in this repository. Each one is typed only where it is used.

## Proposed hosting

| Part | Proposal | Reason |
| --- | --- | --- |
| Database and passwords | Supabase, Frankfurt (`eu-central-1`) | Supabase [has no Middle East region](https://supabase.com/docs/guides/platform/regions) |
| API and frontend | Two web services on Render, Frankfurt | [Same city](https://render.com/docs/regions) as the database, and one host for both |

This is only the staging choice. The location for real seller data needs its own decision before production.

## What the owner prepares

1. **GitHub**: connect the account, and choose an owner and a name for a private repository.
2. **Supabase**: a new project used only for staging, on PostgreSQL 17, in Frankfurt.
   - Keep the database password in a password manager.
   - [Turn off new sign-ups](https://supabase.com/docs/guides/auth/general-configuration) in the Auth settings.
   - Turn on [**Enable IP address forwarding**](https://supabase.com/docs/guides/auth/rate-limits/ip-forwarding) under
     Authentication > Rate Limits. Otherwise Supabase counts every sign-in against the address of the API.
   - Leave `app` out of the exposed schemas of the Data API.
   - Create two or three test users with invented data. Their passwords are set in the dashboard, so no email has to be sent.
   - A free project [pauses after about a week without use](https://supabase.com/docs/guides/platform/free-project-pausing).
3. **Domain**: `app.ledgerpulse.org` for the app and `api.ledgerpulse.org` for the API, and access to its
   DNS. The session cookie is `SameSite=Lax`, so the app and the API must share a site (D10). Two addresses under
   `onrender.com` do not, because it is on the public suffix list.
4. **Render**: an account with a payment method. Free services
   [stop after 15 minutes without traffic](https://render.com/docs/faq) and take about a minute to start again.
   Always-on ones start at [$7 a month each](https://render.com/hosting/nodejs). The API needs a paid one, because the
   [shell](https://render.com/docs/ssh) that runs the administrator command is not part of the free plan.

Invitations and password links go out through Resend, like the leads. Supabase needs no email sender of its own, whose built-in one
[only writes to the project's own team](https://supabase.com/docs/guides/auth/auth-smtp). Its settings for addresses are under
"Links from Supabase itself".

## What to enter, and where

Percent-encode special characters in a password inside a URL, for example `@` as `%40`.

**GitHub**, repository > Settings > Secrets and variables > Actions > New repository secret

| Name | Value |
| --- | --- |
| `MIGRATION_DATABASE_URL` | **Secret.** `postgresql://postgres.<project ref>:<database password>@<pooler host>:5432/postgres?sslmode=require` |

It is never given to Render: the API refuses to start with it.

**Render, API service**, Environment

| Name | Value |
| --- | --- |
| `DATABASE_URL` | **Secret.** `postgresql://app_backend.<project ref>:<app_backend password>@<pooler host>:5432/postgres?sslmode=require` |
| `SUPABASE_SECRET_KEY` | **Secret.** Supabase > Project Settings > API Keys. Starts with `sb_secret_` |
| `SESSION_SECRET` | **Secret.** Random, from `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `CSRF_SECRET` | **Secret.** A second, different one |
| `SUPABASE_URL` | `https://<project ref>.supabase.co`, with nothing after it |
| `APP_ENV` | `staging` |
| `ALLOWED_ORIGINS` | `https://app.ledgerpulse.org`, with no slash at the end |
| `CLIENT_IP_HEADER` | `CF-Connecting-IP`. To be proven on staging before anyone relies on it |
| `PYTHON_VERSION` | `3.13.18` ([all three numbers](https://render.com/docs/python-version) are needed) |

**Render, frontend service**, Environment

| Name | Value |
| --- | --- |
| `NEXT_PUBLIC_API_BASE_URL` | `https://api.ledgerpulse.org`. Public, and read when the app is built |
| `NODE_VERSION` | `22` |

Do not set `DEV_LOGIN_PASSWORD`, `NEXT_PUBLIC_USE_SAMPLE_DATA` or any Supabase key on the frontend.

**Service settings**

| | API | Frontend |
| --- | --- | --- |
| Root directory | `backend` | `frontend` |
| Build | `pip install -r requirements.txt` | `npm ci && npm run build` |
| Start | `uvicorn app.main:create_app --factory --host 0.0.0.0 --port $PORT` | `npm start` |
| Health check | `/health` | `/` |
| Instances | 1, with one process, because the sign-in limits are in memory | 1 |

Render [has no outgoing IPv6](https://render.com/articles/how-to-connect-a-render-service-to-supabase-postgres), and the direct
Supabase address is IPv6 only without an add-on. So use the
[session pooler](https://supabase.com/docs/guides/database/connecting-to-postgres), port 5432, and copy its host from **Connect**
in the dashboard. The backend has not been tested through the transaction pooler, port 6543.

`app_backend` exists only after the first migration, and has no password until the owner sets one (see
`database/README.md`). So the order is: repository, migrations, that password, then the API and the frontend.

## Steps of the deploy

The sign-in code, its limits and the administrator command are built and tested locally. What is left:

1. Done: pushed to `emailali/Seller-Finance`, and CI passes.
2. Done: ran the workflow **Migrate the staging database** with `up`. It needs the `MIGRATION_DATABASE_URL` secret.
3. Done: in the SQL Editor of Supabase, the owner gives the API its own password, then deletes the saved query. A long one with only
   letters and digits needs no encoding in the URL: `alter role app_backend password '<new password>';`
4. Done: the API and the frontend are deployed on their addresses. `NEXT_PUBLIC_API_BASE_URL` was first saved as a Markdown link,
   so the app could not open. The build now refuses that.
5. Done: prepare the signed-in check:
   - In Supabase > Authentication > Users, add `check-owner-a@ledgerpulse.org`, `check-owner-b@ledgerpulse.org` and
     `check-viewer@ledgerpulse.org`, already confirmed, all with one long password that is used nowhere else.
   - Save that password as the GitHub Actions secret `STAGING_CHECK_PASSWORD`.
   - In the Render shell of the API, in the `backend` folder, give the two owners an organization each:
     `python -m app.admin create-organization --name "Check A" --owner-email check-owner-a@ledgerpulse.org`
     `python -m app.admin create-organization --name "Check B" --owner-email check-owner-b@ledgerpulse.org`
6. Done on 2026-12-24, 37 of 37 passed: run the workflow **Check staging**. It signs in as all three, saves and deletes an invented expense, and tries to cross from one
   organization to the other. It can run again after every deploy.

## A new customer

1. In the Render shell of the API, in the `backend` folder: `python -m app.admin create-organization --name "Their shop" --owner-email <their email>`.
   It asks before it creates anything. An owner without an account gets one, and an email with a link to choose a password.
2. The link opens `https://app.ledgerpulse.org/set-password`. The new password signs them in and opens their workspace.
3. If the link ran out, they choose **Forgot your password?** on the sign-in page.
4. They add their own people under the account menu > **Team members**. New ones get an invitation too. Until someone has chosen a password,
   the list says so and offers **Send a new link**.

### Or from Supabase alone

**Authentication > Users > Invite user** works too, with nothing else to do:

1. The link leads to `/set-password`. The new password signs the person in.
2. If a team added this email already, that workspace opens. If not, the person gets an empty workspace of their own, called "My workspace",
   and can rename it in the account menu.
3. Later they sign in with email and password, on any device.

To put someone into an existing workspace, use **Team members**, before or after. Someone who has two workspaces chooses one at sign-in and
switches in the account menu. The settings under "Links from Supabase itself" must be made once.

**Keep sign-ups off in Supabase.** Everyone with an account gets a workspace, so the invitation is what keeps strangers out.

## Links from Supabase itself

The app sends its own links, so this matters only for an email that is sent from the Supabase dashboard, such as **Invite user** or **Send
password recovery**. Without these settings such a link leads to the wrong address, [`http://localhost:3000` in a new
project](https://supabase.com/docs/guides/auth/redirect-urls).

1. **Authentication > URL Configuration**
   - Site URL: `https://app.ledgerpulse.org`
   - Redirect URLs: `https://app.ledgerpulse.org/set-password`
2. **Authentication > Emails**, in the templates **Invite user** and **Reset password**: replace the address of the link,
   `{{ .ConfirmationURL }}`, with `{{ .SiteURL }}/set-password#{{ .TokenHash }}`.

The app works without the second step. But a mail program that opens links in advance
[uses up a link of the first kind](https://supabase.com/docs/guides/auth/auth-email-templates#email-prefetching), and none of the second.

## What watches the service

- **Monitor** runs every three hours on GitHub. It asks whether the API is ready, whether raw files are deleted in time, and whether search
  engines may still read the public pages. A problem opens an issue in the repository, which GitHub emails to everyone who watches it.
- **Known holes in dependencies** runs every Monday.
- GitHub [turns scheduled workflows off](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) in public
  repositories after 60 days without activity, and can start them late. For a faster alarm, point an uptime service at
  `https://api.ledgerpulse.org/health/cleanup` as well. It answers 503 when a deletion is late.

## Leads from the public page

- **Read them:** Supabase > Table Editor, schema `outreach`, table `leads`. The API can add a lead and cannot read one.
- **Get an email for each:** make a Resend account with the address that shall get the notices, and an API key with sending access only.
  In Render, open the API service > Environment, add `RESEND_API_KEY` and `LEADS_TO`, and choose **Save and deploy**. Until then the
  form tells visitors that their message is saved and was not emailed.
- **The sender:** without `LEADS_FROM`, Resend's test sender is used, and it only delivers to the address of the Resend account itself.
  For any other `LEADS_TO`, verify the domain in Resend first and set `LEADS_FROM`, such as `LedgerPulse <leads@ledgerpulse.org>`.
- **See what happened:** run the workflow **Check lead delivery**. It lists when messages were saved and emailed, and prints no names or
  addresses. The API log in Render has one line for each: accepted by Resend with its id, or not emailed with the reason.
- **Junk:** a message that looks like junk arrives as "Message to check from the website", so a mail filter can sort it.
- **Show a contact address (optional):** set `NEXT_PUBLIC_CONTACT_EMAIL` on the web service to an alias on the domain, and deploy again.

## Search engines

The public pages are the front page of `https://ledgerpulse.org`, `/guides` and the guides. All others say `noindex`, and `robots.txt` lets
crawlers in so that they can read that.

1. In [Search Console](https://search.google.com/search-console), add a **Domain** property for `ledgerpulse.org`, and add the TXT record it
   shows at the DNS provider. This covers every subdomain and needs no deploy.
2. Under **Sitemaps**, submit `https://ledgerpulse.org/sitemap.xml`.
3. With **URL inspection**, request indexing for `https://ledgerpulse.org/` and `https://ledgerpulse.org/guides`.

### Two addresses, one web service

`seller-finance-web` answers for `ledgerpulse.org`, `www.ledgerpulse.org` and `app.ledgerpulse.org`. All three are custom domains of it in
Render. `frontend/lib/addresses.ts` decides which page is found where:

| Asked for | Answer |
| --- | --- |
| `ledgerpulse.org/` | The public page |
| `/welcome` on any address | Moved (301) to `ledgerpulse.org/` |
| `www.ledgerpulse.org/...` | Moved to the same path on `ledgerpulse.org`. Render does this before the app sees it |
| `/guides/...` and `/sitemap.xml` on `app.`, or on the `onrender.com` address | Moved to the same path on `ledgerpulse.org` |
| `ledgerpulse.org/analytics` and the other pages of the app | Moved to the same path on `app.ledgerpulse.org` |

A slash at the end is dropped in the same step. Every address except `ledgerpulse.org` sends `X-Robots-Tag: noindex` with the pages it keeps.
The app, its cookie and the API stay on `app.` and `api.`. **Check staging** tests all of this as Googlebot.

**`seller-finance-web` needs a paid instance.** On the free plan it sleeps after 15 minutes without a visitor, and Render then answers
`robots.txt` [with "disallow all"](https://render.com/docs/free) and pages with a loading screen. Google reads that as a ban.

These addresses are the defaults in the code, so no variable is needed in Render. If `NEXT_PUBLIC_SITE_URL` or `NEXT_PUBLIC_APP_URL` is set
on the web service, or `PUBLIC_SITE_ORIGIN` on the API service, it wins. For another domain, set all three and deploy the API first.
**`ledgerpulse.org` does not belong in `ALLOWED_ORIGINS`:** the API already takes the interest form from there, and an origin in that list may
also use a visitor's sign-in.

Google no longer shows questions and answers from `FAQPage` data in its results
([since May 2026](https://developers.google.com/search/docs/appearance/structured-data/faqpage)), and shows software only with a price and a
real rating. The data helps machines understand the page and changes nothing about how a result looks.

## Checked live on 2026-12-23 and 2026-12-24

- Both addresses answer over HTTPS. `/ready` passes, so the API reaches the database as `app_backend` and cannot bypass row-level
  security.
- Another website is refused, a form post is refused, and the API description is off. The app's files hold no key.
- The sixth wrong password from one address gets 429, and a second address is counted apart. Invented `X-Forwarded-For`,
  `True-Client-IP`, `X-Real-IP` and `Forwarded` headers change nothing, and Cloudflare itself refuses a request that brings its own
  `CF-Connecting-IP`.
- Many visitors at once: with **Enable IP address forwarding** off, about 50 wrong sign-ins from many addresses made sign-in answer
  503 for a while (12 of 38). With it on, the same test gave no 503 (0 of 38). Keep it on.
- The app opens on every page with the sign-in screen, and a wrong password gets a clear message.
- **Check staging** passed: cookie, expenses, versions, reversal, the separation of two organizations, the viewer role, a removed
  member, CSRF and sign-out.
- **Not seen yet:** the signed-in pages of the live app in a browser. The same screens were checked against a local backend.
