# Seller Ledger: frontend

Next.js App Router frontend for reconciling Amazon.ae and Noon sales, fees and payouts in AED.
It runs on sample data in development until a backend URL is set. A production build without that URL
stops with an error unless `NEXT_PUBLIC_USE_SAMPLE_DATA=true`.

## Run it

Needs Node 22.18 or later.

    npm install
    npm run dev        # http://localhost:3000

Checks: `npm test`, `npm run typecheck`, `npm run lint`, `npm run build`. `npm run test:contract` checks the API client
against the real backend and needs Python and a database, see `../tests/README.md`.

`npm test` runs Vitest. The tests cover the API client, sign-in and sessions, the expense drawer, the
privacy text and the block on sample data in production.

**Demo and staging only.** Hold real seller data until the backend enforces file deletion and passes a
two-tenant isolation test. Until then `components/layout/privacy-dialog.tsx` must describe raw-file
deletion as a plan, and a test checks that it does.

## Structure

    app/                    Routes, layout, globals.css (all design tokens)
    components/ui/          shadcn/ui components
    components/shared/      TactileButton, StatusBadge, Money, Segmented, Card
    components/layout/      SidebarLayout, header, filters, theme, privacy
    components/session/     Sign-in, organization chooser, session state
    components/expenses/    ExpenseCalculatorDrawer, form, list, provider
    components/dashboard/   Overview, KPI cards, chart, bridge, advisor flags
    components/analytics/   Key figures, four charts, statements table
    components/uploads/     Upload form, preview with both sides, result, earlier uploads
    lib/api.ts              FinanceApi interface and HTTP client
    lib/mock-api.ts         Sample data behind the same interface
    lib/types.ts            Wire types
    lib/money.ts            Exact AED arithmetic

Tailwind v4 is configured in CSS, so the tokens live in the `@theme` block of `app/globals.css`
and there is no `tailwind.config.ts`.

## Money rules

- Amounts are decimal strings on the wire and in state, for example `"1250.50"`.
- Expense totals come from the server. The browser never adds up entries.
- Sample data sums use BigInt fils through `lib/money.ts`. Do not call `Number()` or `parseFloat()` on an amount.
- `toPlotValue` is the one exception. It positions chart marks and labels the axis, and is never summed.
- The backend must quantize to two decimals before it responds. `lib/contract.ts` rejects JSON numbers,
  `"1250.505"` and `"1E+3"`, and the page shows an error instead of a figure.
- Render amounts with `<Money>`, which applies JetBrains Mono and tabular figures.

## Scheduled expenses

An expense dated after today in the UAE is scheduled. It is tagged, listed under Upcoming with its own
subtotal, and left out of every actual total until its date arrives. This comes from the date alone, so
there is no field to store. Any total the backend computes must apply the same rule in UAE time.

## Connect FastAPI

Copy `.env.example` to `.env.local` and set `NEXT_PUBLIC_API_BASE_URL`. The endpoints are in
`backend/README.md`. The app and the API must be on one site, or the browser will not send the cookie.
Locally, open both as `localhost`.

- **Session:** the cookie is `HttpOnly`, so scripts cannot read it. `components/session/` asks
  `/v1/auth/me` who is signed in on every page load. A 401 on any request returns to sign-in and keeps a
  half-typed entry in memory. Signing out forgets it.
- **Several tabs** share one session. When one signs in, signs out or switches organization, the others follow.
- **CSRF:** `lib/api.ts` keeps the token in memory and sends it with every change.
- **Idempotency keys:** create one key for each thing a person does, and send the same key and details on
  every retry. A new entry's key lives in its draft, and a reversal's in `ExpenseProvider`.
- **Versions:** an edit sends the version it started from. A 409 keeps what was typed.
- **Reports:** the overview and flag routes do not exist yet. Their 404 shows as "not available yet".
