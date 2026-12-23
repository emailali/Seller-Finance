"""Every error leaves the API as {"detail": "<one readable sentence>"}, which is what frontend/lib/api.ts shows."""

import logging
import secrets
import traceback
from collections.abc import Sequence
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

MAX_PROBLEMS = 3
MAX_FIELD_LENGTH = 60


class ErrorBody(BaseModel):
    detail: str


class AppError(Exception):
    """An expected problem. `detail` is shown to the person, so write it for them."""

    def __init__(self, detail: str, status_code: int = 400, headers: dict[str, str] | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code
        self.headers = headers


# Pydantic's own text can quote the input, so each known type gets its own wording and the rest stay general.
_MESSAGES = {
    "missing": "is required",
    "extra_forbidden": "is not a known field",
    "string_type": "must be text",
    "string_too_short": "must have at least {min_length} character(s)",
    "string_pattern_mismatch": "has a character that is not allowed",
    "string_too_long": "must have at most {max_length} characters",
    "literal_error": "must be one of: {expected}",
    "enum": "must be one of: {expected}",
    "bool_type": "must be true or false",
    "bool_parsing": "must be true or false",
    "int_type": "must be a whole number",
    "int_parsing": "must be a whole number",
    "greater_than": "must be greater than {gt}",
    "greater_than_equal": "must be at least {ge}",
    "less_than": "must be less than {lt}",
    "less_than_equal": "must be at most {le}",
    "uuid_type": "is not a valid id",
    "uuid_parsing": "is not a valid id",
    "date_type": "must be a date such as 2026-12-31",
    "date_parsing": "must be a date such as 2026-12-31",
    "date_from_datetime_parsing": "must be a date such as 2026-12-31",
    "date_from_datetime_inexact": "must be a date such as 2026-12-31",
}


def _describe(problem: dict[str, Any]) -> str:
    kind = problem["type"]
    if kind == "json_invalid":
        return "The request is not valid JSON"
    if kind == "money":
        message = problem["msg"]
    elif kind == "value_error":  # raised by our own validators
        message = problem["msg"].removeprefix("Value error, ")
    else:
        message = _MESSAGES.get(kind, "is not valid").format_map(problem.get("ctx") or {})

    # The first part says where the value came from: body, query, path, header or cookie.
    path = [f"item {part + 1}" if isinstance(part, int) else str(part) for part in problem["loc"][1:]]
    field = " ".join(path).replace("_", " ")[:MAX_FIELD_LENGTH] or "request"
    return f"{field[0].upper()}{field[1:]} {message}"


def describe_problems(problems: Sequence[dict[str, Any]]) -> str:
    shown = [_describe(problem) for problem in problems[:MAX_PROBLEMS]]
    if len(problems) > MAX_PROBLEMS:
        shown.append(f"{len(problems) - MAX_PROBLEMS} more to fix")
    return ". ".join(shown) + "."


def answer(status_code: int, detail: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(ErrorBody(detail=detail).model_dump(), status_code, headers)


async def _on_app_error(_: Request, error: AppError) -> JSONResponse:
    return answer(error.status_code, error.detail, error.headers)


async def _on_invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    return answer(422, describe_problems(error.errors()))


async def _on_http_error(_: Request, error: HTTPException) -> JSONResponse:
    detail = error.detail if isinstance(error.detail, str) else HTTPStatus(error.status_code).phrase
    return answer(error.status_code, detail, dict(error.headers or {}))


async def _on_busy_database(_: Request, __: PoolTimeout) -> JSONResponse:
    logger.error("No database connection became free in time")
    return answer(503, "The service is busy. Please try again in a moment.", {"Retry-After": "5"})


class UnexpectedErrorMiddleware:
    """Turns any other exception into a plain 500.

    It runs inside the CORS middleware. FastAPI's own handler for Exception runs outside it, so the browser would
    refuse to show the answer to the frontend.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def tracked_send(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, tracked_send)
        except Exception as error:
            reference = secrets.token_hex(4)
            # The message is left out on purpose: a database error can quote the row, which may hold private data.
            logger.error(
                "Unexpected %s, reference %s, %s\n%s",
                type(error).__name__,
                reference,
                scope["method"],
                "".join(traceback.format_tb(error.__traceback__)),
            )
            if started:
                raise RuntimeError(f"The response was cut off, reference {reference}") from None
            detail = f"Something went wrong on our side. If it happens again, quote reference {reference}."
            await answer(500, detail)(scope, receive, send)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _on_app_error)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _on_invalid_request)  # type: ignore[arg-type]
    app.add_exception_handler(HTTPException, _on_http_error)  # type: ignore[arg-type]
    app.add_exception_handler(PoolTimeout, _on_busy_database)  # type: ignore[arg-type]
    app.add_middleware(UnexpectedErrorMiddleware)
