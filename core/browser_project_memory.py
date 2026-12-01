"""Bounded, explicit browser enrollment for the disposable project-memory review."""
from __future__ import annotations

import hashlib
import ipaddress
import re
import secrets
import threading
import time
from urllib.parse import urlsplit

from fastapi import Request

from core.cache_layer import AgentCacheScope

COOKIE = "__Host-arc-project-review"
SESSION_SECONDS = 15 * 60
_CODE = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", re.ASCII)


def _digest(value: str | None) -> bytes | None:
    return hashlib.sha256(value.encode("ascii")).digest() if value and _CODE.fullmatch(value) else None


class BrowserProjectReview:
    """One server-owned project/locus; unrelated to agent bearer auth."""

    def __init__(self, *, origin: str, project_id: str, locus_id: str,
                 refs: tuple[tuple[str, str], ...]):
        url = urlsplit(origin)
        if (url.scheme != "https" or url.hostname not in {"127.0.0.1", "::1"}
                or url.username is not None or url.password is not None or not url.port
                or url.path or url.query or url.fragment
                or origin != f"https://{url.netloc}"):
            raise ValueError("review requires a fixed HTTPS numeric loopback origin")
        if not 1 <= len(refs) <= 3 or len(set(refs)) != len(refs) or not all(
            len(ref) == 2 and all(_REF.fullmatch(part) for part in ref) for ref in refs
        ):
            raise ValueError("invalid owner-defined project fact selection")
        self.origin = origin
        self.host = url.netloc
        self.scope = AgentCacheScope(project_id, "arc-browser-review", locus_id, "browser-review")
        self.refs = refs
        self._lock = threading.Lock()
        self._bootstrap_issued = False
        self._bootstrap_digest: bytes | None = None
        self._bootstrap_deadline = 0.0
        self._session_digest: bytes | None = None
        self._session_deadline = 0.0

    def issue_bootstrap(self) -> str:
        """Trusted operator/test harness only. Never exposed in HTML or an HTTP response."""
        with self._lock:
            if self._bootstrap_issued:
                raise RuntimeError("bootstrap already issued for this review process")
            self._bootstrap_issued = True
            code = secrets.token_urlsafe(32)
            self._bootstrap_digest = _digest(code)
            self._bootstrap_deadline = time.monotonic() + 5 * 60
            return code

    def accepts(self, request: Request) -> bool:
        try:
            loopback = bool(request.client and ipaddress.ip_address(request.client.host).is_loopback)
        except ValueError:
            return False
        # Direct loopback only; don't run behind an accessible server/proxy.
        return bool(loopback and request.url.scheme == "https"
                    and request.headers.getlist("host") == [self.host]
                    and request.headers.getlist("origin") == [self.origin]
                    and request.headers.getlist("sec-fetch-site") == ["same-origin"]
                    and request.headers.get("content-type", "").partition(";")[0].lower() == "application/json")

    def unlock(self, bootstrap: str) -> str | None:
        attempted = _digest(bootstrap)
        with self._lock:
            if (attempted is None or self._bootstrap_digest is None
                    or time.monotonic() >= self._bootstrap_deadline
                    or not secrets.compare_digest(attempted, self._bootstrap_digest)):
                return None
            self._bootstrap_digest = None
            token = secrets.token_urlsafe(32)
            self._session_digest = _digest(token)
            self._session_deadline = time.monotonic() + SESSION_SECONDS
            return token

    def active(self, token: str | None) -> bool:
        digest = _digest(token)
        with self._lock:
            return bool(digest is not None and self._session_digest is not None
                        and time.monotonic() < self._session_deadline
                        and secrets.compare_digest(digest, self._session_digest))

    def revoke(self, token: str | None) -> None:
        digest = _digest(token)
        with self._lock:
            if (digest is not None and self._session_digest is not None
                    and secrets.compare_digest(digest, self._session_digest)):
                self._session_digest = None
