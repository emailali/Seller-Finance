# Tests

`db/` tests the database as `app_backend`, the only role the API will use. It covers tenant isolation on all 22 tables,
foreign keys, rights, sessions, members and roles, expense rules, races between two transactions, and upload rules.

`backend/` tests the API: sign-in, sessions, CSRF, members, roles, expenses, uploads, hostile files, settings, money, errors, health checks and the tenant
transaction helpers. Tests that need a
database are skipped when `TEST_DATABASE_URL` is not set.

`contract/` starts the real API on a real database for the tests in `frontend/contract-tests/`. Those use the frontend's own
API client and checks (`lib/api.ts` and `lib/contract.ts`) over HTTP, so a change on one side that the other does not know
fails there. They live in `frontend/` because they need its packages. The only additions are the cookie and `Origin` that a
browser would send, and a way to take away the API's right to read expenses, which causes a genuine 500.

`staging/check.py` checks a deployed API with invented users. The workflow **Check staging** runs it by hand, see
`docs/STAGING_SETUP.md`. `staging/load.py` puts load on it, and `staging/monitor.py` is the look that **Monitor** takes every three hours.

`security/find_secrets.py` looks for keys in the repository, its history and the built frontend.

CI is set up to run the others on every push.

Run them from the repository root, one after the other, against a **local, throwaway** database. They leave rows behind and
change the password of `app_backend`, so they refuse any host other than this computer.

```bash
docker run -d --name ledger-test -e POSTGRES_PASSWORD=local_only -p 127.0.0.1:54322:5432 postgres:17
export MIGRATION_DATABASE_URL='postgresql://postgres:local_only@127.0.0.1:54322/postgres'
export TEST_DATABASE_URL="$MIGRATION_DATABASE_URL"

psql "$MIGRATION_DATABASE_URL" -v ON_ERROR_STOP=1 -f tests/db/supabase_roles.sql   # plain PostgreSQL only
./database/migrate.sh up && ./database/migrate.sh verify
python -m pip install -r backend/requirements.txt
python -m pip install -r tests/backend/requirements.txt
python -m pytest tests/db
python -m pytest tests/backend
npm --prefix frontend ci && npm --prefix frontend run test:contract
```

The contract tests start `python`. Set `CONTRACT_PYTHON` if the backend's packages are in another one.

A new table in `app` fails `test_the_table_list_is_complete` until it is added to `db/support.py` with a seeded row. A new
composite foreign key does the same in `db/test_foreign_keys.py`. A new API endpoint fails the contract tests until it
is added to the list in `frontend/contract-tests/expenses.test.ts`.
