import hashlib
import io
import os
import wave
import time

import pytest

from core.private_media import PrivateMediaStore


def _wav() -> bytes:
    stream = io.BytesIO()
    with wave.open(stream, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(16000)
        writer.writeframes(b"\x00\x00" * 160)
    return stream.getvalue()


def test_private_folders_encrypted_bytes_and_profile_scoped_parent(tmp_path):
    store = PrivateMediaStore(tmp_path / "private")
    doc_consent = store.grant_consent(profile_id="owner", purpose="documents",
                                      proof_ref="admin-reviewed-doc", expires_at=time.time() + 3600)
    audio_consent = store.grant_consent(profile_id="owner", purpose="audio",
                                        proof_ref="admin-reviewed-audio", expires_at=time.time() + 3600)
    doc = store.add(profile_id="owner", kind="documents", mime="text/plain",
                    data=b"private notes", consent_ref=doc_consent, captured_at=100.0)
    audio = store.add(profile_id="owner", kind="audio", mime="audio/wav",
                      data=_wav(), consent_ref=audio_consent, parent_id=doc.id)
    assert audio.parent_id == doc.id and audio.depth == 1
    assert store.get(doc.id, profile_id="owner")[1] == b"private notes"
    assert doc.source_sha256 == hashlib.sha256(b"private notes").hexdigest()
    assert b"private notes" not in (store.root / "documents" / f"{doc.id}.bin").read_bytes()
    assert os.stat(store.root).st_mode & 0o077 == 0
    with pytest.raises(KeyError):
        store.get(doc.id, profile_id="other")
    other_consent = store.grant_consent(profile_id="other", purpose="audio",
                                        proof_ref="reviewed-other", expires_at=time.time() + 3600)
    with pytest.raises(ValueError):
        store.add(profile_id="other", kind="audio", mime="audio/wav",
                  data=_wav(), consent_ref=other_consent, parent_id=doc.id)
    store.revoke_consent(doc_consent, profile_id="owner")
    with pytest.raises(PermissionError):
        store.get(doc.id, profile_id="owner")


def test_rejects_signature_mismatch_and_broad_directory_permissions(tmp_path):
    store = PrivateMediaStore(tmp_path / "private")
    consent = store.grant_consent(profile_id="owner", purpose="audio",
                                  proof_ref="reviewed", expires_at=time.time() + 3600)
    with pytest.raises(ValueError):
        store.add(profile_id="owner", kind="audio", mime="audio/wav",
                  data=b"fake audio", consent_ref=consent)
    os.chmod(store.root / "pictures", 0o755)
    with pytest.raises(ValueError):
        PrivateMediaStore(store.root)


def test_rejects_deep_recursive_attachment(tmp_path):
    store = PrivateMediaStore(tmp_path / "private")
    consent = store.grant_consent(profile_id="owner", purpose="documents",
                                  proof_ref="reviewed", expires_at=time.time() + 3600)
    parent = None
    for _ in range(9):
        item = store.add(profile_id="owner", kind="documents", mime="text/plain",
                         data=b"segment", consent_ref=consent, parent_id=parent)
        parent = item.id
    with pytest.raises(ValueError, match="depth"):
        store.add(profile_id="owner", kind="documents", mime="text/plain",
                  data=b"too deep", consent_ref=consent, parent_id=parent)


def test_rejects_missing_or_wrong_purpose_consent(tmp_path):
    store = PrivateMediaStore(tmp_path / "private")
    consent = store.grant_consent(profile_id="owner", purpose="documents",
                                  proof_ref="reviewed", expires_at=time.time() + 3600)
    with pytest.raises(PermissionError):
        store.add(profile_id="owner", kind="documents", mime="text/plain",
                  data=b"private", consent_ref="unknown")
    with pytest.raises(PermissionError):
        store.add(profile_id="owner", kind="audio", mime="audio/wav",
                  data=_wav(), consent_ref=consent)
