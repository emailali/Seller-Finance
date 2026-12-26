"""Runs the real API for the contract tests in frontend/contract-tests. Never deploy this file.

It is the app from backend/app with a real, local database and the development sign-in. The additions are four
addresses outside the API. /test/break and /test/repair take away and give back the API's right to read expenses, so
that a request can fail with a genuine 500. /test/organization does what an administrator does with app/admin.py, and
/test/link gives the token that an email would hold.
"""

import os
import socket
import sys
from pathlib import Path
from urllib.parse import parse_qs

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests" / "db")]

import psycopg  # noqa: E402
import uvicorn  # noqa: E402
from app.admin import create_organization  # noqa: E402
from app.main import create_app  # noqa: E402
from app.settings import Settings, load_settings  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402
from starlette.responses import PlainTextResponse  # noqa: E402
from starlette.types import ASGIApp, Receive, Scope, Send  # noqa: E402
from support import backend_url, local_owner_url  # noqa: E402

FAULTS = {
    "/test/break": "revoke select on app.live_expenses from app_backend",
    "/test/repair": "grant select on app.live_expenses to app_backend",
}


def with_test_addresses(app: FastAPI, owner: psycopg.Connection) -> ASGIApp:
    async def serve(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] in FAULTS:
            owner.execute(FAULTS[scope["path"]])
            await PlainTextResponse("done")(scope, receive, send)
        elif scope["type"] == "http" and scope["path"] == "/test/organization":
            asked = parse_qs(scope["query_string"].decode())
            organization_id = await run_in_threadpool(
                create_organization,
                app.state.database,
                app.state.identity_provider,
                asked["name"][0],
                asked["email"][0],
            )
            await PlainTextResponse(str(organization_id))(scope, receive, send)
        elif scope["type"] == "http" and scope["path"] == "/test/link":
            link = app.state.identity_provider.password_link(parse_qs(scope["query_string"].decode())["email"][0])
            await PlainTextResponse(link.token)(scope, receive, send)
        else:
            await app(scope, receive, send)

    return serve


def main() -> None:
    for name in Settings.model_fields:  # nothing from the real environment
        os.environ.pop(name.upper(), None)
    owner_url = local_owner_url()
    with psycopg.connect(owner_url, autocommit=True) as owner:
        owner.execute(FAULTS["/test/repair"])  # in case an earlier run was stopped halfway
        os.environ.update(
            APP_ENV="development",
            DATABASE_URL=backend_url(owner, owner_url),
            SESSION_SECRET="contract-tests-only-session-secret-0123",
            CSRF_SECRET="contract-tests-only-csrf-secret-4567890",
            ALLOWED_ORIGINS="http://localhost:3000",
            DEV_LOGIN_PASSWORD="contract-tests-only",
        )
        app = with_test_addresses(create_app(load_settings(env_file=None)), owner)
        with socket.create_server(("127.0.0.1", 0)) as listener:
            # The test runner reads the port from this line. Requests wait in the socket until the app is ready.
            print(f"PORT {listener.getsockname()[1]}", flush=True)
            uvicorn.Server(uvicorn.Config(app, log_level="warning")).run(sockets=[listener])


if __name__ == "__main__":
    main()
