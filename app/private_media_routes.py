"""Loopback-only, admin-authenticated private media endpoints."""

from __future__ import annotations

import hashlib
from dataclasses import asdict

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from core import offline_ledger
from core.media_auth import media_admin_authorized
from core.private_media import MAX_BYTES, PrivateMediaStore
from core.profiles import get_profile


router = APIRouter(prefix="/api/private-media", tags=["private-media"])
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _authorize(request: Request) -> JSONResponse | None:
    if request.client is None or request.client.host not in LOOPBACK:
        return JSONResponse({"error": "private media is loopback only"}, status_code=403)
    if not media_admin_authorized(request.headers.get("authorization")):
        return JSONResponse({"error": "private media administrator credential required"}, status_code=401)
    return None


class ConsentRequest(BaseModel):
    profile_id: str = Field(min_length=1, max_length=64)
    purpose: str
    proof_ref: str = Field(min_length=1, max_length=512)
    expires_at: float


@router.post("/consents")
async def register_consent(request: Request, body: ConsentRequest):
    denied = _authorize(request)
    if denied is not None:
        return denied
    if get_profile(body.profile_id) is None:
        return JSONResponse({"error": "unknown profile"}, status_code=404)
    try:
        consent_id = PrivateMediaStore().grant_consent(
            profile_id=body.profile_id, purpose=body.purpose,
            proof_ref=body.proof_ref, expires_at=body.expires_at)
        offline_ledger.record_work(
            actor="media-admin", event_type="media_consent_registered",
            title="Private media consent reference registered", project="Arc private media",
            metadata={"consent_id": consent_id, "profile_id": body.profile_id,
                      "purpose": body.purpose, "expires_at": body.expires_at,
                      "proof_ref_sha256": hashlib.sha256(body.proof_ref.encode()).hexdigest()},
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception:
        return JSONResponse({"error": "consent registration or provenance failed"}, status_code=500)
    return {"consent_id": consent_id, "profile_id": body.profile_id,
            "purpose": body.purpose, "expires_at": body.expires_at}


@router.post("/consents/{consent_id}/revoke")
async def revoke_consent(request: Request, consent_id: str, profile_id: str):
    denied = _authorize(request)
    if denied is not None:
        return denied
    try:
        PrivateMediaStore().revoke_consent(consent_id, profile_id=profile_id)
        offline_ledger.record_work(
            actor="media-admin", event_type="media_consent_revoked",
            title="Private media consent revoked", project="Arc private media",
            metadata={"consent_id": consent_id, "profile_id": profile_id},
        )
    except KeyError:
        return JSONResponse({"error": "active consent not found"}, status_code=404)
    except Exception:
        return JSONResponse({"error": "consent revocation or provenance failed"}, status_code=500)
    return {"consent_id": consent_id, "revoked": True}


@router.post("/assets")
async def upload_asset(
    request: Request, file: UploadFile = File(...), profile_id: str = Form(...),
    kind: str = Form(...), consent_ref: str = Form(...),
    parent_id: str | None = Form(None), captured_at: float | None = Form(None),
):
    denied = _authorize(request)
    if denied is not None:
        return denied
    if get_profile(profile_id) is None:
        return JSONResponse({"error": "unknown profile"}, status_code=404)
    if kind == "biometrics":
        return JSONResponse({"error": "face enrollment requires a reviewed consent and model configuration"},
                            status_code=409)
    data = await file.read(MAX_BYTES + 1)
    try:
        if kind == "pictures":
            try:
                from core.image_packet import encode_image_packet
            except ImportError:
                return JSONResponse({"error": "install requirements-media.txt for pictures"}, status_code=503)
            encode_image_packet(data)  # decode and bound pixels before storage
        asset = PrivateMediaStore().add(
            profile_id=profile_id, kind=kind,
            mime=(file.content_type or "").split(";", 1)[0].strip().lower(),
            data=data, consent_ref=consent_ref, parent_id=parent_id,
            captured_at=captured_at,
        )
        offline_ledger.record_work(
            actor="media-admin", event_type="private_media_ingest",
            title="Private media asset ingested", project="Arc private media",
            metadata={"asset_id": asset.id, "profile_id": asset.profile_id,
                      "kind": asset.kind, "source_sha256": asset.source_sha256,
                      "parent_id": asset.parent_id, "captured_at_claim": asset.captured_at,
                      "ingested_at": asset.ingested_at,
                      "consent_ref_sha256": hashlib.sha256(consent_ref.encode()).hexdigest()},
        )
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except (ValueError, UnicodeError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception:
        return JSONResponse({"error": "private media ingest or provenance failed"}, status_code=500)
    return {"asset": asdict(asset), "source_filename_retained": False}


@router.get("/assets")
async def list_assets(request: Request, profile_id: str, limit: int = 100):
    denied = _authorize(request)
    if denied is not None:
        return denied
    try:
        assets = PrivateMediaStore().list_for_profile(profile_id, limit=limit)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return {"assets": [asdict(asset) for asset in assets]}


@router.get("/assets/{asset_id}")
async def download_asset(request: Request, asset_id: str, profile_id: str):
    denied = _authorize(request)
    if denied is not None:
        return denied
    try:
        asset, data = PrivateMediaStore().get(asset_id, profile_id=profile_id)
    except (KeyError, FileNotFoundError):
        return JSONResponse({"error": "private media asset not found"}, status_code=404)
    except PermissionError:
        return JSONResponse({"error": "media consent is inactive"}, status_code=403)
    except Exception:
        return JSONResponse({"error": "private media integrity check failed"}, status_code=500)
    return Response(data, media_type=asset.mime, headers={
        "Content-Disposition": f'attachment; filename="{asset.id}"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })


@router.get("/assets/{asset_id}/preview")
async def preview_picture(request: Request, asset_id: str, profile_id: str):
    denied = _authorize(request)
    if denied is not None:
        return denied
    try:
        asset, data = PrivateMediaStore().get(asset_id, profile_id=profile_id)
        if asset.kind != "pictures":
            return JSONResponse({"error": "asset is not a picture"}, status_code=400)
        from core.image_packet import encode_image_packet
        packet = encode_image_packet(data)
    except (KeyError, FileNotFoundError):
        return JSONResponse({"error": "private media asset not found"}, status_code=404)
    except PermissionError:
        return JSONResponse({"error": "media consent is inactive"}, status_code=403)
    except ImportError:
        return JSONResponse({"error": "install requirements-media.txt for pictures"}, status_code=503)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return Response(packet.preview_webp, media_type="image/webp", headers={
        "Content-Disposition": f'attachment; filename="{asset.id}-preview.webp"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "X-Arc-Source-SHA256": packet.original_sha256,
        "X-Arc-Original-Bytes": str(packet.original_bytes),
        "X-Arc-Preview-Bytes": str(len(packet.preview_webp)),
    })
