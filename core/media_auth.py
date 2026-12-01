"""Private media administration credential; no profile label is a login."""

from __future__ import annotations

import hmac
import os
import stat


def media_admin_authorized(authorization: str | None) -> bool:
    path = os.environ.get("ARC_MEDIA_ADMIN_TOKEN_FILE")
    if not path:
        return False
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                    info.st_mode & 0o077 or info.st_size > 256):
                return False
            expected = os.read(fd, 257).decode("ascii").strip()
        finally:
            os.close(fd)
    except (OSError, UnicodeError):
        return False
    scheme, _, token = (authorization or "").partition(" ")
    return (len(expected) >= 32 and scheme.lower() == "bearer" and bool(token)
            and hmac.compare_digest(expected, token))
