"""Reject unauthenticated or oversized media bodies before multipart parsing."""

from __future__ import annotations

from typing import Callable

from starlette.responses import JSONResponse

from core.media_auth import media_admin_authorized
from core.private_media import MAX_BYTES


MAX_BODY = MAX_BYTES + 64 * 1024
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class _BodyTooLarge(Exception):
    pass


class PrivateMediaGuardMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive: Callable, send: Callable):
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/private-media"):
            await self.app(scope, receive, send)
            return
        client = scope.get("client")
        if not client or client[0] not in LOOPBACK:
            await JSONResponse({"error": "private media is loopback only"}, status_code=403)(scope, receive, send)
            return
        headers = {name.lower(): value for name, value in scope.get("headers", [])}
        authorization = headers.get(b"authorization", b"").decode("ascii", errors="ignore")
        if not media_admin_authorized(authorization):
            await JSONResponse({"error": "private media administrator credential required"}, status_code=401)(
                scope, receive, send)
            return
        try:
            length = int(headers.get(b"content-length", b"0"))
        except ValueError:
            length = MAX_BODY + 1
        if length > MAX_BODY or length < 0:
            await JSONResponse({"error": "private media request is too large"}, status_code=413)(
                scope, receive, send)
            return
        total = 0

        async def limited_receive():
            nonlocal total
            message = await receive()
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > MAX_BODY:
                    raise _BodyTooLarge
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLarge:
            await JSONResponse({"error": "private media request is too large"}, status_code=413)(
                scope, receive, send)
