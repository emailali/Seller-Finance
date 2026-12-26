"""Settings from environment variables. See docs/ENVIRONMENT_VARIABLES.md."""

import os
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict
from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ENV_FILE = Path(__file__).parent.parent / ".env"
BACKEND_ROLE = "app_backend"
ENCRYPTED = {"require", "verify-ca", "verify-full"}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
MIN_SECRET_LENGTH = 32


class SettingsError(RuntimeError):
    """Names the variables that are wrong and never shows their values."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_ignore_empty=True, extra="ignore", frozen=True, hide_input_in_errors=True)

    # No default: a deploy that forgets it must not run with the relaxed development rules.
    app_env: Literal["development", "staging", "production"]
    database_url: SecretStr | None = None
    session_secret: SecretStr | None = Field(default=None, min_length=MIN_SECRET_LENGTH)
    csrf_secret: SecretStr | None = Field(default=None, min_length=MIN_SECRET_LENGTH)
    allowed_origins: Annotated[tuple[str, ...], NoDecode] = ()
    # The public pages. They may send the interest form and nothing else.
    public_site_origin: str = "https://ledgerpulse.org"
    supabase_url: str | None = None
    supabase_secret_key: SecretStr | None = None
    client_ip_header: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{1,60}$")
    session_hours: int = Field(default=12, ge=1, le=24 * 7)
    dev_login_password: SecretStr | None = Field(default=None, min_length=12)
    # Leads are always saved. With these two they are also emailed.
    resend_api_key: SecretStr | None = None
    leads_to: str | None = Field(default=None, pattern=r"^[^\s@<>]{1,64}@[^\s@<>]+\.[^\s@<>]+$")
    leads_from: str = Field(default="LedgerPulse <onboarding@resend.dev>", pattern=r"^[^\r\n]{3,200}$")
    raw_file_max_age_hours: int = Field(default=24, ge=1, le=24)

    @property
    def is_development(self) -> bool:
        return self.app_env == "development"

    @property
    def app_origin(self) -> str:
        """The address of the app, for links in emails. The first of ALLOWED_ORIGINS."""
        return self.allowed_origins[0] if self.allowed_origins else "http://localhost:3000"

    @field_validator("database_url")
    @classmethod
    def _uses_the_restricted_role(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            try:
                user = str(conninfo_to_dict(value.get_secret_value()).get("user", ""))
            except ProgrammingError:
                raise ValueError("is not a valid PostgreSQL connection string") from None
            # The Supabase pooler adds the project to the name: app_backend.<project>
            if user.split(".")[0] != BACKEND_ROLE:
                raise ValueError(f"must connect as {BACKEND_ROLE}, which cannot bypass row-level security")
        return value

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        return tuple(part.strip() for part in value.split(",") if part.strip()) if isinstance(value, str) else value

    @field_validator("supabase_url")
    @classmethod
    def _supabase_address(cls, value: str | None) -> str | None:
        return value.removesuffix("/") if value else value

    @field_validator("supabase_secret_key")
    @classmethod
    def _is_the_secret_key(cls, value: SecretStr | None) -> SecretStr | None:
        # The publishable key and the older service_role key sit next to it in the dashboard.
        if value is not None and not value.get_secret_value().startswith("sb_secret_"):
            raise ValueError("must be the key that starts with sb_secret_")
        return value

    @field_validator("client_ip_header")
    @classmethod
    def _is_set_by_the_proxy(cls, value: str | None) -> str | None:
        if value is not None and value.lower() in {"x-forwarded-for", "forwarded"}:
            raise ValueError("must be a header that the proxy overwrites. Visitors can write their own X-Forwarded-For")
        return value

    @model_validator(mode="after")
    def _check_environment(self) -> "Settings":
        problems = [
            f"ALLOWED_ORIGINS must list exact origins such as https://app.example.com ({position} is not one)"
            for position, origin in enumerate(self.allowed_origins, start=1)
            if not _is_exact_origin(origin, allow_local_http=self.is_development)
        ]
        if not _is_exact_origin(self.public_site_origin, allow_local_http=self.is_development):
            problems.append("PUBLIC_SITE_ORIGIN must be one exact origin such as https://example.com")
        if (
            self.session_secret
            and self.csrf_secret
            and (self.session_secret.get_secret_value() == self.csrf_secret.get_secret_value())
        ):
            problems.append("CSRF_SECRET must be different from SESSION_SECRET")
        if self.supabase_url and not _is_exact_origin(self.supabase_url, allow_local_http=self.is_development):
            problems.append("SUPABASE_URL must be the project address alone, such as https://abc.supabase.co")
        if self.is_development and bool(self.supabase_url) != bool(self.supabase_secret_key):
            problems.append("SUPABASE_URL and SUPABASE_SECRET_KEY go together")
        if self.supabase_url and self.dev_login_password:
            problems.append("DEV_LOGIN_PASSWORD cannot be used together with SUPABASE_URL")
        if bool(self.resend_api_key) != bool(self.leads_to):
            problems.append("RESEND_API_KEY and LEADS_TO go together")
        if not self.is_development:
            if self.dev_login_password:
                problems.append("DEV_LOGIN_PASSWORD is for development only")
            problems += [
                f"{name.upper()} is required"
                for name in (
                    "database_url",
                    "session_secret",
                    "csrf_secret",
                    "allowed_origins",
                    "supabase_url",
                    "supabase_secret_key",
                    "client_ip_header",
                )
                if not getattr(self, name)
            ]
            if self.database_url and _ssl_mode(self.database_url) not in ENCRYPTED:
                problems.append("DATABASE_URL must set sslmode to require, verify-ca or verify-full")
            if os.environ.get("MIGRATION_DATABASE_URL"):
                problems.append("MIGRATION_DATABASE_URL must never be given to the running backend")
        if problems:
            raise ValueError("; ".join(problems))
        return self


def _ssl_mode(url: SecretStr) -> object:
    return conninfo_to_dict(url.get_secret_value()).get("sslmode")


def _is_exact_origin(origin: str, *, allow_local_http: bool) -> bool:
    try:
        parts = urlsplit(origin)
        rebuilt = f"{parts.scheme}://{parts.netloc}"
        _ = parts.port  # raises if it is not a number
    except ValueError:
        return False
    if origin != rebuilt or not parts.hostname or "*" in origin or "@" in origin:
        return False
    return parts.scheme == "https" or (parts.scheme == "http" and allow_local_http and parts.hostname in LOCAL_HOSTS)


def _describe(location: tuple[int | str, ...], message: str) -> str:
    message = message.removeprefix("Value error, ")
    # A problem found by _check_environment has no location and already names the variable.
    return f"{str(location[0]).upper()}: {message}" if location else message


def load_settings(env_file: Path | None = ENV_FILE) -> Settings:
    try:
        return Settings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as error:
        problems = [
            _describe(problem["loc"], problem["msg"])
            for problem in error.errors(include_input=False, include_url=False, include_context=False)
        ]
    # Raised outside the except block, so the original error and its input are not attached.
    raise SettingsError("The backend cannot start. " + "; ".join(problems))
