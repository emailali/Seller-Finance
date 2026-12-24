"""Checks on every request that can change something, before any endpoint runs.

The CSRF token itself is checked in sessions.py, where the session is known. Together they cover login too, which has
no session yet.
"""

import re

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from app.errors import answer

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# The one address that takes a file. A web form cannot send this content type either, so another website still needs a
# permission from CORS that it does not get.
_FILE_ADDRESS = re.compile(r"/v1/uploads/[^/]+/files")


class RequestGuardMiddleware:
    def __init__(self, app: ASGIApp, allowed_origins: tuple[str, ...]) -> None:
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in SAFE_METHODS:
            headers = Headers(scope=scope)
            origins = headers.getlist("origin")
            if len(origins) != 1 or origins[0] not in self.allowed_origins:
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
