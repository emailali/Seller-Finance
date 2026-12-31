# UAE marketplace financial intelligence

Reconciles Amazon.ae and Noon sales, fees and payouts, in AED or any other currency with two decimals or none.

| Folder | Holds | State |
| --- | --- | --- |
| `frontend/` | Next.js app. Run every npm command from here | Sign-in and expenses work with the backend. Reports show only as sample data |
| `backend/` | FastAPI and Pydantic service. See its README | Sign-in, organizations, members, expenses and uploads. Files are opened and checked, no figures are read yet, and there are no reports |
| `database/` | Supabase PostgreSQL migrations and row-level security. See its README | Applied to the staging project |
| `tests/` | Tests that cross services: tenant isolation, contract, end to end. See its README | Database, backend and contract tests written. CI in `.github/workflows/ci.yml` |
| `docs/` | Source of truth. Read `IMPLEMENTATION_TRACKER.md` first | Written |

**Staging only.** No real seller data until Gate S passes. See `docs/RELEASE_SIGN_OFF.md`.
