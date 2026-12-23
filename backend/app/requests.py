"""What every request body has in common."""

from pydantic import BaseModel, ConfigDict


class RequestBody(BaseModel):
    """An unknown field is refused, so a typing mistake is never ignored."""

    model_config = ConfigDict(extra="forbid")


def storable(value: str) -> str:
    # PostgreSQL text cannot hold a zero character. Pydantic already refuses text that is not valid Unicode.
    if "\0" in value:
        raise ValueError("has a character that cannot be saved")
    return value


def not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("is required")
    return value.strip()
