"""Which websites may call the API, and checks on every request that can change something, before any endpoint runs.

The CSRF token itself is checked in sessions.py, where the session is known. Together they cover login too, which has
no session yet.
"""

import re

from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.errors import answer

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# The one address that takes a file. A web form cannot send this content type either, so another website still needs a
# permission from CORS that it does not get.
_FILE_ADDRESS = re.compile(r"/v1/uploads/[^/]+/files")

# The one address that the public pages use. They have their own origin and need no sign-in, so they get nothing else.
LEADS_ADDRESS = "/v1/leads"

# On every answer, also an error or a refusal. The API sends data, so a browser has nothing to run, frame or guess.
_HEADERS = {
    "Strict-Transport-Security": "max-age=31536000",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-site",
    "X-Robots-Tag": "noindex",
}
_DEVELOPER_PAGES = ("/docs", "/redoc")  # they exist in development only, and load their scripts from elsewhere


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(_HEADERS)
            await send(message)

        is_plain = scope["type"] != "http" or scope["path"] in _DEVELOPER_PAGES
        await self.app(scope, receive, send if is_plain else send_with_headers)


class CorsMiddleware:
    """The app may read answers with its cookie. The public pages may only send the interest form, without a cookie."""

    def __init__(self, app: ASGIApp, app_origins: tuple[str, ...], site_origin: str, app_headers: list[str]) -> None:
        self.for_the_app = CORSMiddleware(
            app,
            allow_origins=list(app_origins),
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=app_headers,
        )
        self.for_leads = CORSMiddleware(
            app, allow_origins=[*app_origins, site_origin], allow_methods=["POST"], allow_headers=["Content-Type"]
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        is_lead = scope["type"] == "http" and scope["path"] == LEADS_ADDRESS
        await (self.for_leads if is_lead else self.for_the_app)(scope, receive, send)


class RequestGuardMiddleware:
    def __init__(self, app: ASGIApp, app_origins: tuple[str, ...], site_origin: str) -> None:
        self.app = app
        self.app_origins = frozenset(app_origins)
        self.lead_origins = self.app_origins | {site_origin}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in SAFE_METHODS:
            headers = Headers(scope=scope)
            origins = headers.getlist("origin")
            allowed = self.lead_origins if scope["path"] == LEADS_ADDRESS else self.app_origins
            if len(origins) != 1 or origins[0] not in allowed:
                await answer(403, "This request did not come from the app.")(scope, receive, send)
                return
            if scope["method"] == "POST" and _FILE_ADDRESS.fullmatch(scope["path"]):
                if headers.getlist("content-type") != ["application/octet-stream"]:
                    await answer(415, "Send the file as application/octet-stream.")(scope, receive, send)
                    return
            elif not _is_json_or_empty(headers):
                await answer(415, "Send the request as JSON.")(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _is_json_or_empty(headers: Headers) -> bool:
    content_types = headers.getlist("content-type")
    if not content_types:
        # The frontend sends no content type when there is no body, for example to restore an expense.
        return headers.get("content-length", "0") == "0" and "transfer-encoding" not in headers
    return len(content_types) == 1 and content_types[0].split(";")[0].strip().lower() == "application/json"
