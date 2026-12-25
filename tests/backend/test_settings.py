"""The backend refuses to start with missing or unsafe settings, and never shows their values."""

import pytest
from app.main import create_app
from app.settings import SettingsError, load_settings
from fastapi.testclient import TestClient

SESSION = "session-secret-for-tests-only-0123456789"
CSRF = "csrf-secret-for-tests-only-0123456789abc"
STAGING = {
    "APP_ENV": "staging",
    "DATABASE_URL": "postgresql://app_backend:pass-word@db.example.com/postgres?sslmode=require",
    "SESSION_SECRET": SESSION,
    "CSRF_SECRET": CSRF,
    "ALLOWED_ORIGINS": "https://app.example.com, https://www.example.com",
    "SUPABASE_URL": "https://abc.supabase.co",
    "SUPABASE_SECRET_KEY": "sb_secret_only-for-tests",
    "CLIENT_IP_HEADER": "CF-Connecting-IP",
}


def problem_with(environment, **changes: str | None) -> str:
    environment(**{name: value for name, value in (STAGING | changes).items() if value is not None})
    with pytest.raises(SettingsError) as error:
        load_settings(env_file=None)
    assert error.value.__cause__ is None
    assert error.value.__context__ is None
    return str(error.value)


@pytest.mark.parametrize("app_env", ["staging", "production"])
def test_complete_settings_load(environment, app_env):
    environment(**STAGING | {"APP_ENV": app_env})
    settings = load_settings(env_file=None)
    assert settings.allowed_origins == ("https://app.example.com", "https://www.example.com")
    assert settings.raw_file_max_age_hours == 24
    assert not settings.is_development


def test_supabase_in_development(environment):
    supabase = {"APP_ENV": "development", "SUPABASE_URL": "http://localhost:54321/"}
    environment(**supabase, SUPABASE_SECRET_KEY="sb_secret_x")
    assert load_settings(env_file=None).supabase_url == "http://localhost:54321"
    environment(**supabase)
    with pytest.raises(SettingsError, match="go together"):
        load_settings(env_file=None)
    environment(**supabase, SUPABASE_SECRET_KEY="sb_secret_x", DEV_LOGIN_PASSWORD="long-enough-password")
    with pytest.raises(SettingsError, match="DEV_LOGIN_PASSWORD"):
        load_settings(env_file=None)


def test_development_needs_only_its_name(environment):
    environment(APP_ENV="development")
    assert load_settings(env_file=None).database_url is None


@pytest.mark.parametrize("app_env", [None, "", "prod", "test"])
def test_environment_is_never_guessed(environment, app_env):
    assert "APP_ENV" in problem_with(environment, APP_ENV=app_env)


@pytest.mark.parametrize("app_env", ["staging", "production"])
@pytest.mark.parametrize("name", [name for name in STAGING if name != "APP_ENV"])
@pytest.mark.parametrize("value", [None, ""], ids=["missing", "empty"])
def test_required_variable(environment, app_env, name, value):
    assert f"{name} is required" in problem_with(environment, **{"APP_ENV": app_env, name: value})


def test_every_missing_variable_is_named_at_once(environment):
    environment(APP_ENV="production")
    with pytest.raises(SettingsError) as error:
        load_settings(env_file=None)
    for name in STAGING:
        if name == "APP_ENV":
            continue
        assert name in str(error.value)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DATABASE_URL", "postgresql://postgres:pass-word@db.example.com/postgres?sslmode=require"),
        ("DATABASE_URL", "postgresql://service_role:pass-word@db.example.com/postgres?sslmode=require"),
        ("DATABASE_URL", "postgresql://db.example.com/postgres?sslmode=require"),
        ("DATABASE_URL", "postgresql://app_backend:pass-word@db.example.com/postgres"),
        ("DATABASE_URL", "postgresql://app_backend:pass-word@db.example.com/postgres?sslmode=prefer"),
        ("DATABASE_URL", "pass-word"),
        ("SESSION_SECRET", "pass-word"),
        ("CSRF_SECRET", "pass-word"),
        ("CSRF_SECRET", SESSION),
        ("ALLOWED_ORIGINS", "*"),
        ("ALLOWED_ORIGINS", "https://*.example.com"),
        ("ALLOWED_ORIGINS", "http://app.example.com"),
        ("ALLOWED_ORIGINS", "http://localhost:3000"),
        ("ALLOWED_ORIGINS", "https://app.example.com/"),
        ("ALLOWED_ORIGINS", "https://app.example.com/path"),
        ("ALLOWED_ORIGINS", "https://user@app.example.com"),
        ("ALLOWED_ORIGINS", "https://app.example.com:port"),
        ("ALLOWED_ORIGINS", "null"),
        ("PUBLIC_SITE_ORIGIN", "https://example.com/"),
        ("PUBLIC_SITE_ORIGIN", "https://example.com,https://evil.example"),
        ("PUBLIC_SITE_ORIGIN", "http://example.com"),
        ("PUBLIC_SITE_ORIGIN", "*"),
        ("SESSION_HOURS", "0"),
        ("SESSION_HOURS", "169"),
        ("DEV_LOGIN_PASSWORD", "pass-word-long-enough"),
        ("SUPABASE_URL", "http://project.supabase.co"),
        ("SUPABASE_URL", "http://localhost:54321"),
        ("SUPABASE_URL", "https://project.supabase.co/rest/v1"),
        ("SUPABASE_URL", "project.supabase.co"),
        ("SUPABASE_SECRET_KEY", "sb_publishable_pass-word"),
        ("SUPABASE_SECRET_KEY", "eyJpass-word"),
        ("CLIENT_IP_HEADER", "X-Forwarded-For"),
        ("CLIENT_IP_HEADER", "not a header"),
        ("RAW_FILE_MAX_AGE_HOURS", "25"),
        ("RAW_FILE_MAX_AGE_HOURS", "0"),
        ("MIGRATION_DATABASE_URL", "postgresql://postgres:pass-word@db.example.com/postgres"),
    ],
)
def test_unsafe_value_is_refused_without_showing_it(environment, name, value):
    message = problem_with(environment, **{name: value})
    assert name in message
    for secret in ("pass-word", SESSION, CSRF):
        assert secret not in message


def test_pooler_user_name_is_accepted(environment):
    url = "postgresql://app_backend.abcdef:pass-word@pooler.example.com:5432/postgres?sslmode=require"
    environment(**STAGING | {"DATABASE_URL": url})
    assert load_settings(env_file=None).database_url.get_secret_value() == url


def test_printing_the_settings_shows_no_secret(environment):
    environment(**STAGING)
    text = repr(load_settings(env_file=None))
    for secret in ("pass-word", SESSION, CSRF, "sb_secret_"):
        assert secret not in text


def test_env_file_is_read(environment, tmp_path):
    file = tmp_path / ".env"
    file.write_text("APP_ENV=development\nRAW_FILE_MAX_AGE_HOURS=12\n")
    assert load_settings(env_file=file).raw_file_max_age_hours == 12


def test_api_description_is_only_public_in_development(environment, development):
    assert TestClient(create_app(development)).get("/openapi.json").status_code == 200
    environment(**STAGING)
    staging = TestClient(create_app(load_settings(env_file=None)))
    assert [staging.get(path).status_code for path in ("/openapi.json", "/docs", "/redoc")] == [404] * 3
