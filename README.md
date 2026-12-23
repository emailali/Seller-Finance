# UAE marketplace financial intelligence

Reconciles Amazon.ae and Noon sales, fees and payouts in AED.

| Folder | Holds | State |
| --- | --- | --- |
| `frontend/` | Next.js app. Run every npm command from here | Sign-in and expenses work with the backend. Reports show only as sample data |
| `backend/` | FastAPI and Pydantic service. See its README | Sign-in, organizations, members and expenses. No reports yet |
| `database/` | Supabase PostgreSQL migrations and row-level security. See its README | Migrations written, not yet applied to Supabase |
| `tests/` | Tests that cross services: tenant isolation, contract, end to end. See its README | Database, backend and contract tests written. CI in `.github/workflows/ci.yml` |
| `docs/` | Source of truth. Read `IMPLEMENTATION_TRACKER.md` first | Written |

**Demo and staging only.** No real seller data until Gate S passes. See `docs/SECURITY_THREAT_MODEL.md`.
