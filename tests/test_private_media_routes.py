import os
import io
import time
from unittest.mock import patch

import httpx
import pytest
from PIL import Image

from app.server import app
from core import offline_ledger


@pytest.mark.asyncio
async def test_private_media_route_requires_admin_and_keeps_profiles_separate(tmp_path):
    token = tmp_path / "admin.token"
    token.write_text("s" * 40)
    token.chmod(0o600)
    environment = {"ARC_MEDIA_ADMIN_TOKEN_FILE": str(token),
                   "ARC_PRIVATE_WORKSPACE_DIR": str(tmp_path / "private")}
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 12345))
    with (patch.dict(os.environ, environment),
          patch.object(offline_ledger, "DB_PATH", tmp_path / "ledger.sqlite3"),
          patch("app.private_media_routes.get_profile", return_value={"id": "owner"})):
        async with httpx.AsyncClient(transport=transport, base_url="http://local") as client:
            parts = {"file": ("secret.txt", b"private text", "text/plain")}
            fields = {"profile_id": "owner", "kind": "documents", "consent_ref": "consent-1"}
            denied = await client.post("/api/private-media/assets", data=fields, files=parts)
            assert denied.status_code == 401
            headers = {"Authorization": "Bearer " + "s" * 40}
            consent = await client.post("/api/private-media/consents", json={
                "profile_id": "owner", "purpose": "documents", "proof_ref": "reviewed-doc",
                "expires_at": time.time() + 3600}, headers=headers)
            assert consent.status_code == 200, consent.text
            fields["consent_ref"] = consent.json()["consent_id"]
            created = await client.post("/api/private-media/assets", data=fields,
                                        files=parts, headers=headers)
            assert created.status_code == 200, created.text
            asset_id = created.json()["asset"]["id"]
            assert "secret.txt" not in created.text
            allowed = await client.get(f"/api/private-media/assets/{asset_id}",
                                       params={"profile_id": "owner"}, headers=headers)
            assert allowed.status_code == 200 and allowed.content == b"private text"
            assert allowed.headers["content-disposition"].startswith("attachment;")
            other = await client.get(f"/api/private-media/assets/{asset_id}",
                                     params={"profile_id": "other"}, headers=headers)
            assert other.status_code == 404
            listing = await client.get("/api/private-media/assets", params={"profile_id": "owner"},
                                       headers=headers)
            assert [item["id"] for item in listing.json()["assets"]] == [asset_id]

            picture = io.BytesIO()
            Image.new("RGB", (640, 320), "blue").save(picture, format="PNG")
            picture_consent = await client.post("/api/private-media/consents", json={
                "profile_id": "owner", "purpose": "pictures", "proof_ref": "reviewed-image",
                "expires_at": time.time() + 3600}, headers=headers)
            assert picture_consent.status_code == 200, picture_consent.text
            photo = await client.post("/api/private-media/assets",
                                      data={"profile_id": "owner", "kind": "pictures",
                                            "consent_ref": picture_consent.json()["consent_id"]},
                                      files={"file": ("photo.png", picture.getvalue(), "image/png")},
                                      headers=headers)
            assert photo.status_code == 200, photo.text
            photo_id = photo.json()["asset"]["id"]
            preview = await client.get(f"/api/private-media/assets/{photo_id}/preview",
                                       params={"profile_id": "owner"}, headers=headers)
            assert preview.status_code == 200 and preview.headers["content-type"] == "image/webp"
            assert len(preview.content) == int(preview.headers["x-arc-preview-bytes"])
            revoked = await client.post(
                f"/api/private-media/consents/{fields['consent_ref']}/revoke",
                params={"profile_id": "owner"}, headers=headers)
            assert revoked.status_code == 200, revoked.text
            inactive = await client.get(f"/api/private-media/assets/{asset_id}",
                                        params={"profile_id": "owner"}, headers=headers)
            assert inactive.status_code == 403


@pytest.mark.asyncio
async def test_private_media_rejects_remote_client_before_parsing(tmp_path):
    token = tmp_path / "admin.token"
    token.write_text("s" * 40)
    token.chmod(0o600)
    with patch.dict(os.environ, {"ARC_MEDIA_ADMIN_TOKEN_FILE": str(token)}):
        transport = httpx.ASGITransport(app=app, client=("203.0.113.5", 12345))
        async with httpx.AsyncClient(transport=transport, base_url="http://local") as client:
            response = await client.post("/api/private-media/assets",
                                         headers={"Authorization": "Bearer " + "s" * 40},
                                         content=b"not multipart")
            assert response.status_code == 403


@pytest.mark.asyncio
async def test_recording_page_is_local_and_requires_visible_start():
    local = httpx.ASGITransport(app=app, client=("127.0.0.1", 12345))
    async with httpx.AsyncClient(transport=local, base_url="http://local") as client:
        response = await client.get("/private-media/record")
        assert response.status_code == 200
        assert 'id="start"' in response.text and 'id="stop"' in response.text
        policy = response.headers["content-security-policy"]
        assert "default-src 'none'" in policy
        assert "style-src 'self'" in policy
        assert "script-src 'self'" in policy
        assert "unsafe-inline" not in policy
        assert "<style" not in response.text
        for stylesheet in ("private_record.css", "permission_cards.css"):
            assert f'href="/static/{stylesheet}"' in response.text
            css = await client.get(f"/static/{stylesheet}")
            assert css.status_code == 200
            assert "text/css" in css.headers["content-type"]
            assert "#C5F07A" in css.text  # Canonical focus/link color survives route CSP.
        card_script = await client.get("/static/permission_cards.js")
        assert card_script.status_code == 200
        assert 'createElement("style")' not in card_script.text
        assert '"microphone", "camera", "saving"' in card_script.text
        privacy = await client.get("/static/privacy_permissions.html")
        assert 'href="/static/privacy_permissions.css"' in privacy.text
        assert "<style" not in privacy.text
        assert (await client.get("/static/privacy_permissions.css")).status_code == 200
    remote = httpx.ASGITransport(app=app, client=("203.0.113.5", 12345))
    async with httpx.AsyncClient(transport=remote, base_url="http://remote") as client:
        assert (await client.get("/private-media/record")).status_code == 403
