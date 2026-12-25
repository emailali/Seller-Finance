"""/health says the process is alive. /ready says it can serve requests. Neither gives a reason away."""

import time

import pytest
from app.main import create_app
from app.settings import load_settings
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

NOT_READY = {"detail": "The service is not ready."}
UNREACHABLE = "postgresql://app_backend:pass-word@127.0.0.1:1/postgres"


@pytest.fixture
def client_for(environment):
    clients = []

    def start(url: str | None) -> TestClient:
        environment(APP_ENV="development", **({"DATABASE_URL": url} if url else {}))
        client = TestClient(create_app(load_settings(env_file=None)))
        client.__enter__()
        clients.append(client)
        return client

    yield start
    for client in clients:
        client.__exit__(None, None, None)


@pytest.mark.parametrize("url", [None, UNREACHABLE], ids=["no database", "unreachable database"])
def test_alive_but_not_ready(client_for, caplog, url):
    client = client_for(url)
    assert (client.get("/health").status_code, client.get("/health").json()) == (200, {"status": "ok"})
    started = time.monotonic()
    response = client.get("/ready")
    assert (response.status_code, response.json()) == (503, NOT_READY)
    assert time.monotonic() - started < 4
    assert "pass-word" not in caplog.text


def test_the_api_stays_out_of_search_engines(client_for, database_url):
    client = client_for(database_url)
    for path in ("/health", "/ready", "/health/cleanup"):
        assert client.get(path).headers["x-robots-tag"] == "noindex", path


def test_ready(client_for, database_url):
    response = client_for(database_url).get("/ready")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_not_ready_with_a_wrong_password(client_for, database_url):
    response = client_for(make_conninfo(database_url, password="wrong")).get("/ready")
    assert (response.status_code, response.json()) == (503, NOT_READY)


def test_not_ready_when_the_schema_is_out_of_reach(client_for, owner, database_url):
    client = client_for(database_url)
    owner.execute("revoke usage on schema app from app_backend")
    try:
        assert client.get("/ready").json() == NOT_READY
    finally:
        owner.execute("grant usage on schema app to app_backend")
    assert client.get("/ready").status_code == 200


def test_not_ready_when_the_role_can_bypass_row_level_security(client_for, owner, database_url):
    client = client_for(database_url)
    owner.execute("alter role app_backend bypassrls")
    try:
        assert client.get("/ready").json() == NOT_READY
    finally:
        owner.execute("alter role app_backend nobypassrls")
