"""C5: every error is {"detail": "<text>"}, with nothing internal in it."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

import psycopg
import pytest
from app.errors import AppError
from app.main import create_app
from app.money import MoneyInput
from fastapi import HTTPException, Query
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout
from pydantic import BaseModel, ConfigDict, Field, field_validator

ORIGIN = "http://localhost:3000"
PRIVATE = "buyer@example.com"


class Item(BaseModel):
    name: str


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: MoneyInput
    expense_date: date
    category: Literal["Rent", "Other"]
    note: str = Field(default="", max_length=5)
    items: list[Item] = []

    @field_validator("note")
    @classmethod
    def _no_numbers(cls, value: str) -> str:
        if value.isdigit():
            raise ValueError("must not be only digits")
        return value


VALID = {"amount": "5.00", "expense_date": "2026-12-23", "category": "Rent"}


@pytest.fixture
def client(development):
    app = create_app(development)

    @app.post("/test/body")
    def body(value: Body) -> dict[str, str]:
        return {"amount": str(value.amount)}

    @app.get("/test/query")
    def query(limit: Annotated[int, Query(ge=1)], owner: UUID | None = None) -> None: ...

    @app.get("/test/raise/{kind}")
    def fail(kind: str) -> None:
        raise {
            "app": AppError("This entry has already been reversed.", 409),
            "list": HTTPException(400, detail=[{"loc": ["secret"]}]),
            "busy": PoolTimeout(PRIVATE),
            "bug": RuntimeError(PRIVATE),
            "database": psycopg.errors.CheckViolation(f"Failing row contains ({PRIVATE})"),
        }[kind]

    @app.get("/test/response")
    def wrong_response() -> Item:
        return {"name": 5, "extra": PRIVATE}  # type: ignore[return-value]

    with TestClient(app, raise_server_exceptions=False, headers={"Origin": ORIGIN}) as client:
        yield client


def detail_of(response, status: int) -> str:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/json"
    body = response.json()
    assert list(body) == ["detail"]
    assert isinstance(body["detail"], str)
    return body["detail"]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"amount": 5.5}, 'Amount must be an amount written as text, such as "1250.50".'),
        ({"amount": "1.005"}, "Amount must have at most 12 digits and two decimal places."),
        ({"expense_date": PRIVATE}, "Expense date must be a date such as 2026-12-31."),
        ({"category": PRIVATE}, "Category must be one of: 'Rent' or 'Other'."),
        ({"note": "too long"}, "Note must have at most 5 characters."),
        ({"note": "123"}, "Note must not be only digits."),
        ({"other": 1}, "Other is not a known field."),
        ({"items": [{"name": "a"}, {}]}, "Items item 2 name is required."),
        ({"items": 5}, "Items is not valid."),
        ({"amount": 1, "category": 1}, None),
    ],
    ids=str,
)
def test_invalid_body(client, changes, expected):
    detail = detail_of(client.post("/test/body", json=VALID | changes), 422)
    assert PRIVATE not in detail
    if expected:
        assert detail == expected
    else:
        assert detail.count(". ") == 1


def test_many_problems_are_cut_short(client):
    detail = detail_of(client.post("/test/body", json={"a": 1, "b": 2}), 422)
    assert detail == "Amount is required. Expense date is required. Category is required. 2 more to fix."


def test_a_long_field_name_is_cut(client):
    detail = detail_of(client.post("/test/body", json=VALID | {"x" * 10_000: 1}), 422)
    assert len(detail) < 100


@pytest.mark.parametrize(
    ("content", "expected"), [("{oops", "The request is not valid JSON."), ("", "Request is required."), ("5", None)]
)
def test_unreadable_body(client, content, expected):
    response = client.post("/test/body", content=content, headers={"Content-Type": "application/json"})
    detail = detail_of(response, 422)
    assert expected is None or detail == expected


def test_invalid_query(client):
    assert detail_of(client.get("/test/query?limit=0"), 422) == "Limit must be at least 1."
    assert detail_of(client.get("/test/query?limit=1&owner=x"), 422) == "Owner is not a valid id."


def test_application_error(client):
    assert detail_of(client.get("/test/raise/app"), 409) == "This entry has already been reversed."


def test_framework_errors(client):
    assert detail_of(client.get("/nowhere"), 404) == "Not Found"
    response = client.post("/health")
    assert detail_of(response, 405) == "Method Not Allowed"
    assert response.headers["allow"] == "GET"
    assert detail_of(client.get("/test/raise/list"), 400) == "Bad Request"


def test_busy_database(client):
    assert "try again" in detail_of(client.get("/test/raise/busy"), 503)


@pytest.mark.parametrize("path", ["/test/raise/bug", "/test/raise/database", "/test/response"])
def test_unexpected_error_hides_the_cause(client, caplog, path):
    detail = detail_of(client.get(path), 500)
    assert detail.startswith("Something went wrong on our side.")
    for word in (PRIVATE, "Traceback", "Error", "psycopg", ".py"):
        assert word not in detail
    # The log can be matched to the answer, and it holds the place of the error but no data.
    reference = detail.removesuffix(".").split()[-1]
    assert reference in caplog.text
    assert "File " in caplog.text
    assert PRIVATE not in caplog.text


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [("GET", "/test/raise/bug", 500), ("GET", "/test/raise/busy", 503), ("POST", "/test/body", 422)],
)
def test_browser_may_read_the_error(client, method, path, status):
    """Without the CORS headers the frontend would only see "Failed to fetch"."""
    response = client.request(method, path, headers={"Origin": ORIGIN})
    assert response.status_code == status
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"


@pytest.mark.parametrize("origin", ["http://localhost:3001", "https://evil.example", "null"])
def test_other_origins_get_no_access(client, origin):
    assert "access-control-allow-origin" not in client.get("/health", headers={"Origin": origin}).headers


def test_api_description_matches_the_real_error(client):
    description = client.get("/openapi.json").json()
    schema = description["paths"]["/test/body"]["post"]["responses"]["422"]["content"]["application/json"]["schema"]
    assert schema == {"$ref": "#/components/schemas/ErrorBody"}
