"""Checks for the host. Public, so the answers say nothing about the cause."""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.database import Database
from app.errors import AppError, ErrorBody

router = APIRouter(tags=["health"])


class Health(BaseModel):
    status: Literal["ok"] = "ok"


@router.get("/health")
async def health() -> Health:
    """The process is alive. Never touches the database, so an outage there does not restart the API."""
    return Health()


@router.get("/ready", responses={503: {"model": ErrorBody}})
def ready(request: Request) -> Health:
    """The process can serve requests."""
    database: Database | None = request.app.state.database
    if database is None or not database.is_ready():
        raise AppError("The service is not ready.", 503)
    return Health()
