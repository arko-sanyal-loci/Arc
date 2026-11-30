"""Bounded gzip request decoding for Arc's JSON HTTP APIs.

Response gzip is provided by Starlette's GZipMiddleware. WebSocket frames are
outside HTTP content encoding and retain their existing streaming protocol.
"""

from __future__ import annotations

import zlib


MAX_COMPRESSED = 2 * 1024 * 1024
MAX_EXPANDED = 8 * 1024 * 1024


class GzipRequestMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {name.lower(): value for name, value in scope.get("headers", [])}
        encoding = headers.get(b"content-encoding", b"").lower()
        if encoding != b"gzip":
            await self.app(scope, receive, send)
            return

        compressed = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            compressed.extend(event.get("body", b""))
            if len(compressed) > MAX_COMPRESSED:
                await self._reject(send, 413, b'{"error":"compressed request too large"}')
                return
            if not event.get("more_body", False):
                break

        try:
            decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
            body = decoder.decompress(bytes(compressed), MAX_EXPANDED + 1)
            if len(body) > MAX_EXPANDED or decoder.unconsumed_tail:
                await self._reject(send, 413, b'{"error":"expanded request too large"}')
                return
            body += decoder.flush(MAX_EXPANDED + 1 - len(body))
            if len(body) > MAX_EXPANDED:
                await self._reject(send, 413, b'{"error":"expanded request too large"}')
                return
            if not decoder.eof or decoder.unused_data:
                raise zlib.error("incomplete or trailing gzip data")
        except zlib.error:
            await self._reject(send, 400, b'{"error":"invalid gzip request"}')
            return

        clean_headers = [(name, value) for name, value in scope["headers"]
                         if name.lower() not in {b"content-encoding", b"content-length"}]
        clean_headers.append((b"content-length", str(len(body)).encode()))
        next_scope = dict(scope, headers=clean_headers)
        delivered = False

        async def decoded_receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(next_scope, decoded_receive, send)

    @staticmethod
    async def _reject(send, status: int, body: bytes):
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
