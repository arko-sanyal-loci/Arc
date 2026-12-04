"""Encrypted, profile-scoped media in separate local workspace folders.

Only authenticated server routes should call this store. Profile IDs in the
metadata are ownership scopes, not evidence of a person's identity.
"""

from __future__ import annotations

import hashlib
import math
import os
import sqlite3
import stat
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet


ROOT = Path(__file__).resolve().parents[1]
CATEGORIES = {"documents", "pictures", "audio", "video", "biometrics"}
MAX_BYTES = 32 * 1024 * 1024
MAX_DEPTH = 8


def _check_media(kind: str, mime: str, data: bytes) -> None:
    allowed = {
        ("documents", "application/pdf"): data.startswith(b"%PDF-"),
        ("documents", "text/plain"): True,
        ("documents", "text/markdown"): True,
        ("pictures", "image/jpeg"): data.startswith(b"\xff\xd8\xff"),
        ("pictures", "image/png"): data.startswith(b"\x89PNG\r\n\x1a\n"),
        ("pictures", "image/webp"): data.startswith(b"RIFF") and data[8:12] == b"WEBP",
        ("audio", "audio/wav"): data.startswith(b"RIFF") and data[8:12] == b"WAVE",
        ("audio", "audio/webm"): data.startswith(b"\x1a\x45\xdf\xa3"),
        ("video", "video/webm"): data.startswith(b"\x1a\x45\xdf\xa3"),
        ("video", "video/mp4"): data[4:8] == b"ftyp",
        ("biometrics", "image/jpeg"): data.startswith(b"\xff\xd8\xff"),
        ("biometrics", "image/png"): data.startswith(b"\x89PNG\r\n\x1a\n"),
    }
    if (kind, mime) not in allowed or not allowed[(kind, mime)]:
        raise ValueError("media type and file signature do not agree")
    if mime.startswith("text/"):
        data.decode("utf-8")


def _private_dir(path: Path) -> None:
    if not path.exists():
        path.mkdir(mode=0o700, parents=True)
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or
            info.st_mode & 0o077):
        raise ValueError(f"private media directory is not owner-only: {path}")


def _key(path: Path) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        fd = None
    if fd is not None:
        with os.fdopen(fd, "wb") as handle:
            handle.write(Fernet.generate_key())
            handle.flush()
            os.fsync(handle.fileno())
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                info.st_mode & 0o077 or info.st_size > 128):
            raise ValueError("private media key must be a 0600 regular file")
        return os.read(fd, 128)
    finally:
        os.close(fd)


@dataclass(frozen=True)
class MediaAsset:
    id: str
    profile_id: str
    kind: str
    mime: str
    parent_id: str | None
    captured_at: float | None
    ingested_at: float
    source_sha256: str
    byte_count: int
    consent_ref: str
    depth: int


class PrivateMediaStore:
    def __init__(self, root: Path | str | None = None):
        self.root = Path(root or os.getenv("ARC_PRIVATE_WORKSPACE_DIR") or
                         ROOT / "data" / "private")
        _private_dir(self.root)
        for category in CATEGORIES:
            _private_dir(self.root / category)
        self.fernet = Fernet(_key(self.root / "media.key"))
        self.database = self.root / "media.sqlite3"
        fd = os.open(self.database, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError("private media database must be an owner-only regular file")
        finally:
            os.close(fd)
        with self._connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS consents (
                id TEXT PRIMARY KEY, profile_id TEXT NOT NULL,
                purpose TEXT NOT NULL, proof_ref TEXT NOT NULL,
                granted_at REAL NOT NULL, expires_at REAL NOT NULL,
                revoked_at REAL)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS assets (
                id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, kind TEXT NOT NULL,
                mime TEXT NOT NULL, parent_id TEXT, captured_at REAL,
                ingested_at REAL NOT NULL, source_sha256 TEXT NOT NULL,
                byte_count INTEGER NOT NULL, consent_ref TEXT NOT NULL,
                depth INTEGER NOT NULL,
                FOREIGN KEY(parent_id) REFERENCES assets(id))""")
            conn.execute("CREATE INDEX IF NOT EXISTS assets_profile_time ON assets(profile_id, ingested_at DESC)")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.database, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=FULL")
        return conn

    def grant_consent(self, *, profile_id: str, purpose: str,
                      proof_ref: str, expires_at: float) -> str:
        """Register an administrator-reviewed consent reference, not proof itself."""
        now = time.time()
        if (not profile_id or len(profile_id) > 64 or purpose not in CATEGORIES or
                not proof_ref or len(proof_ref) > 512 or not math.isfinite(expires_at) or
                not now < expires_at <= now + 366 * 86400):
            raise ValueError("invalid consent scope, evidence reference, or expiration")
        consent_id = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute("INSERT INTO consents VALUES (?,?,?,?,?,?,NULL)",
                         (consent_id, profile_id, purpose, proof_ref, now, expires_at))
        return consent_id

    def revoke_consent(self, consent_id: str, *, profile_id: str) -> None:
        with self._connect() as conn:
            updated = conn.execute(
                "UPDATE consents SET revoked_at=? WHERE id=? AND profile_id=? AND revoked_at IS NULL",
                (time.time(), consent_id, profile_id),
            ).rowcount
        if not updated:
            raise KeyError("active consent not found")

    def _consent_active(self, conn: sqlite3.Connection, *, consent_ref: str,
                        profile_id: str, kind: str) -> bool:
        row = conn.execute(
            "SELECT 1 FROM consents WHERE id=? AND profile_id=? AND purpose=? "
            "AND revoked_at IS NULL AND expires_at>?",
            (consent_ref, profile_id, kind, time.time()),
        ).fetchone()
        return row is not None

    def add(self, *, profile_id: str, kind: str, mime: str, data: bytes,
            consent_ref: str, parent_id: str | None = None,
            captured_at: float | None = None) -> MediaAsset:
        if (not profile_id or len(profile_id) > 64 or not consent_ref or
                len(consent_ref) > 128 or kind not in CATEGORIES or
                not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES):
            raise ValueError("invalid private media scope or size")
        _check_media(kind, mime, data)
        if captured_at is not None and (not math.isfinite(captured_at) or
                                        not 0 < captured_at < time.time() + 300):
            raise ValueError("invalid claimed capture time")
        asset_id = str(uuid.uuid4())
        now = time.time()
        digest = hashlib.sha256(data).hexdigest()
        target = self.root / kind / f"{asset_id}.bin"
        encrypted = self.fernet.encrypt(data)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not self._consent_active(conn, consent_ref=consent_ref,
                                        profile_id=profile_id, kind=kind):
                raise PermissionError("active consent for this profile and media kind is required")
            depth = 0
            if parent_id:
                parent = conn.execute("SELECT profile_id,depth FROM assets WHERE id=?", (parent_id,)).fetchone()
                if parent is None or parent["profile_id"] != profile_id:
                    raise ValueError("parent asset is missing or belongs to another profile")
                depth = parent["depth"] + 1
                if depth > MAX_DEPTH:
                    raise ValueError("media attachment depth exceeded")
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(encrypted)
                    handle.flush()
                    os.fsync(handle.fileno())
                conn.execute("""INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                             (asset_id, profile_id, kind, mime, parent_id, captured_at,
                              now, digest, len(data), consent_ref, depth))
            except BaseException:
                target.unlink(missing_ok=True)
                raise
        return MediaAsset(asset_id, profile_id, kind, mime, parent_id,
                          captured_at, now, digest, len(data), consent_ref, depth)

    def get(self, asset_id: str, *, profile_id: str) -> tuple[MediaAsset, bytes]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM assets WHERE id=? AND profile_id=?",
                               (asset_id, profile_id)).fetchone()
        if row is None:
            raise KeyError("private media asset not found")
        asset = MediaAsset(**dict(row))
        with self._connect() as conn:
            if not self._consent_active(conn, consent_ref=asset.consent_ref,
                                        profile_id=profile_id, kind=asset.kind):
                raise PermissionError("consent has expired or been revoked")
        path = self.root / asset.kind / f"{asset.id}.bin"
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                    info.st_mode & 0o077 or info.st_size > MAX_BYTES * 2):
                raise ValueError("invalid private media file")
            encrypted = os.read(fd, MAX_BYTES * 2 + 1)
        finally:
            os.close(fd)
        data = self.fernet.decrypt(encrypted)
        if hashlib.sha256(data).hexdigest() != asset.source_sha256:
            raise ValueError("private media content hash mismatch")
        return asset, data

    def list_for_profile(self, profile_id: str, *, limit: int = 100) -> list[MediaAsset]:
        if not profile_id or not 1 <= limit <= 100:
            raise ValueError("invalid private media listing scope")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM assets WHERE profile_id=? ORDER BY ingested_at DESC,id LIMIT ?",
                (profile_id, limit),
            ).fetchall()
        return [MediaAsset(**dict(row)) for row in rows]
