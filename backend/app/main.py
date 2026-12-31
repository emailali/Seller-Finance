"""Builds the API. Run with: uvicorn app.main:create_app --factory"""

import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Response
from fastapi.concurrency import run_in_threadpool

from app import (
    analytics,
    auth,
    cleanup,
    currencies,
    decisions,
    expenses,
    exports,
    fees,
    flags,
    health,
    history,
    identification,
    importing,
    issues,
    leads,
    lifecycle,
    marketplace_accounts,
    organizations,
    overview,
    passwords,
    payouts,
    products,
    reconciliation,
    uploads,
    validation,
)
from app.database import Database
from app.errors import ErrorBody, install_error_handlers
from app.identity import IdentityProvider, SupabaseIdentityProvider, build_identity_provider
from app.mail import build_mail
from app.raw_files import RawFileStore, SupabaseRawFiles, build_raw_file_store
from app.request_guard import CorsMiddleware, RequestGuardMiddleware, SecurityHeadersMiddleware
from app.sessions import CSRF_HEADER, Sessions
from app.settings import Settings, load_settings
from app.sign_in_limits import SignInLimits


def _build_sessions(settings: Settings, database: Database | None) -> Sessions | None:
    if not (database and settings.session_secret and settings.csrf_secret):
        return None  # only possible in development
    return Sessions(database, settings.session_secret, settings.csrf_secret, settings.session_hours)


def _never_cached(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def create_app(
    settings: Settings | None = None,
    identity_provider: IdentityProvider | None = None,
    raw_files: RawFileStore | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    database = Database(settings.database_url) if settings.database_url else None
    provider = identity_provider or build_identity_provider(settings)
    store = raw_files or build_raw_file_store(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if database:
            database.open()
        if app.state.cleanup:
            app.state.cleanup.start()
        yield
        if app.state.cleanup:
            await run_in_threadpool(app.state.cleanup.stop)
        if database:
            await run_in_threadpool(database.close)
        if app.state.mail:
            await run_in_threadpool(app.state.mail.close)
        if isinstance(provider, SupabaseIdentityProvider):
            await run_in_threadpool(provider.close)
        if isinstance(store, SupabaseRawFiles):
            await run_in_threadpool(store.close)

    app = FastAPI(
        title="Seller finance API",
        lifespan=lifespan,
        # The API description is for developers. It is off wherever other people can reach it.
        openapi_url="/openapi.json" if settings.is_development else None,
        responses={422: {"model": ErrorBody, "description": "The request is not valid"}},
    )
    app.state.settings = settings
    app.state.database = database
    app.state.sessions = _build_sessions(settings, database)
    app.state.identity_provider = provider
    app.state.sign_in_limits = SignInLimits()
    app.state.export_limits = exports.ExportLimits()
    app.state.lead_limits = leads.LeadLimits()
    app.state.issue_limits = issues.IssueLimits()
    app.state.link_limits = passwords.LinkLimits()
    app.state.mail = build_mail(settings)
    app.state.raw_files = store
    app.state.cleanup = cleanup.Cleanup(database, store) if database else None
    app.state.upload_slots = uploads.UploadSlots()
    app.state.inspection_places = threading.BoundedSemaphore(uploads.INSPECTIONS_AT_ONCE)

    app.add_middleware(
        RequestGuardMiddleware, app_origins=settings.allowed_origins, site_origin=settings.public_site_origin
    )
    install_error_handlers(app)
    # Added last, so it wraps everything above and every error keeps its CORS headers.
    app.add_middleware(
        CorsMiddleware,
        app_origins=settings.allowed_origins,
        site_origin=settings.public_site_origin,
        app_headers=["Content-Type", CSRF_HEADER, expenses.IDEMPOTENCY_HEADER],
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.include_router(health.router)
    app.include_router(cleanup.router)
    for module in (
        auth,
        passwords,
        organizations,
        currencies,
        history,
        expenses,
        marketplace_accounts,
        uploads,
        identification,
        validation,
        importing,
        decisions,
        analytics,
        lifecycle,
        overview,
        payouts,
        reconciliation,
        fees,
        products,
        flags,
        exports,
        issues,
        leads,
    ):
        app.include_router(module.router, dependencies=[Depends(_never_cached)])
    return app
