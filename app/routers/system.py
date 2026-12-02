"""System health, diagnostics, and runtime settings router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from app import __version__
from app.config import save_settings
from app.network import get_network_diagnostics, test_media_server_reachability, validate_media_server_url
from app.services.standalone_builder import build_standalone_html

router = APIRouter(prefix="/api/system", tags=["system"])


def is_behind_traefik(request: Request) -> bool:
    """Detect Traefik HTTPS termination from standard reverse-proxy headers."""
    return request.headers.get("x-forwarded-proto", "").strip().lower() == "https"


class SettingsUpdateRequest(BaseModel):
    media_server: str | None = None
    media_server_url: str | None = None
    media_server_key: str | None = None
    clear_media_server_key: bool = False
    media_path_map: str | None = None
    default_hardware_profile: str | None = None
    enable_webxr: bool | None = None
    tls_domain: str | None = None
    letsencrypt_email: str | None = None


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    return {
        "status": "ok",
        "version": __version__,
        "platform": settings.platform,
        "media_server": settings.normalized_media_server or None,
        "media_mount_exists": settings.media_path.is_dir(),
        "behind_traefik": is_behind_traefik(request),
    }


@router.get("/status")
async def system_status(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    tls = request.app.state.tls_manager
    behind_traefik = is_behind_traefik(request)
    return {
        "version": __version__,
        "settings": settings.to_public_dict(),
        "network": get_network_diagnostics(settings, behind_traefik=behind_traefik),
        "tls": tls.get_status(behind_traefik=behind_traefik),
        "media_mount_available": settings.media_path.is_dir(),
        "media_server_configured": request.app.state.media_server.is_configured,
    }


@router.get("/network")
async def network_info(request: Request) -> dict[str, Any]:
    return get_network_diagnostics(request.app.state.settings, behind_traefik=is_behind_traefik(request))


class MediaServerTestRequest(BaseModel):
    media_server: str | None = None
    media_server_url: str | None = None
    media_server_key: str | None = None


@router.post("/network/test")
async def test_network_reachability(
    request: Request,
    body: MediaServerTestRequest | None = None,
) -> dict[str, Any]:
    return await test_media_server_reachability(
        request.app.state.settings,
        media_server=body.media_server if body else None,
        media_server_url=body.media_server_url if body else None,
        media_server_key=body.media_server_key if body else None,
    )


@router.get("/standalone/download")
async def download_standalone_player() -> Response:
    """Download a single-file, offline file://-native VRPossible HTML player."""
    html = build_standalone_html()
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="VRPossible-Standalone.html"'},
    )


@router.post("/settings")
async def update_settings(request: Request, body: SettingsUpdateRequest) -> dict[str, Any]:
    settings = request.app.state.settings
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    if "media_server_url" in payload and payload["media_server_url"]:
        try:
            payload["media_server_url"] = validate_media_server_url(payload["media_server_url"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    save_settings(settings, payload)
    request.app.state.media_server._cached_user_id = None
    behind_traefik = is_behind_traefik(request)
    return {
        "ok": True,
        "settings": settings.to_public_dict(),
        "network": get_network_diagnostics(settings, behind_traefik=behind_traefik),
        "media_server_configured": request.app.state.media_server.is_configured,
    }
