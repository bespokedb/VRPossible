"""First-Startup Wizard router: Let's Encrypt (DigitalOcean DNS-01 & Standard), Custom Cert, Local CA."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.config import save_settings
from app.network import get_non_loopback_ipv4s, validate_media_server_url
from app.routers.system import is_behind_traefik
from app.tls_manager import TLSManager

router = APIRouter(prefix="/api/wizard", tags=["wizard"])


class DigitalOceanCertRequest(BaseModel):
    domain: str
    email: str
    do_api_token: str
    staging: bool = False
    propagation_seconds: int = 30
    update_dns_a_record: bool = False
    target_ip: str = ""


class StandardHttpCertRequest(BaseModel):
    domain: str
    email: str
    staging: bool = False


class ManualDnsStartRequest(BaseModel):
    domain: str
    email: str
    staging: bool = False


class CustomCertUploadRequest(BaseModel):
    cert_pem: str
    key_pem: str


class CompleteWizardRequest(BaseModel):
    tls_mode: str = "local_ca"
    media_server: str = ""
    media_server_url: str = ""
    media_server_key: str = ""
    media_path_map: str = ""


@router.get("/status")
async def wizard_status(request: Request) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    settings = request.app.state.settings
    return {
        "tls": tls.get_status(behind_traefik=is_behind_traefik(request)),
        "detected_ips": get_non_loopback_ipv4s(),
        "settings": settings.to_public_dict(),
    }


@router.get("/ca.crt")
async def download_local_ca(request: Request) -> FileResponse:
    tls: TLSManager = request.app.state.tls_manager
    _, _, ca_path = tls.ensure_local_ca_cert()
    if not ca_path.is_file():
        raise HTTPException(status_code=404, detail="Local CA certificate not found")
    return FileResponse(
        path=str(ca_path),
        media_type="application/x-x509-ca-cert",
        filename="vrpossible-root-ca.crt",
    )


@router.post("/tls/digitalocean")
async def wizard_provision_digitalocean(request: Request, body: DigitalOceanCertRequest) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    dns_result: dict[str, Any] | None = None
    if body.update_dns_a_record:
        target_ip = body.target_ip.strip() or (get_non_loopback_ipv4s()[0] if get_non_loopback_ipv4s() else "")
        if not target_ip:
            return {"ok": False, "error": "Could not determine target IP for DigitalOcean A record"}
        dns_result = await tls.upsert_digitalocean_a_record(body.domain, body.do_api_token, target_ip)
        if not dns_result.get("ok"):
            return dns_result

    result = await asyncio.to_thread(
        tls.provision_digitalocean_sync,
        body.domain,
        body.email,
        body.do_api_token,
        body.propagation_seconds,
        body.staging,
    )
    if dns_result:
        result["dns_record"] = dns_result
    return result


@router.post("/tls/letsencrypt-http")
async def wizard_provision_http01(request: Request, body: StandardHttpCertRequest) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    return await asyncio.to_thread(
        tls.provision_letsencrypt_http01_sync,
        body.domain,
        body.email,
        body.staging,
    )


@router.post("/tls/letsencrypt-dns/start")
async def wizard_manual_dns_start(request: Request, body: ManualDnsStartRequest) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    return await tls.start_manual_dns01(body.domain, body.email, body.staging)


@router.post("/tls/letsencrypt-dns/verify")
async def wizard_manual_dns_verify(request: Request) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    return await tls.complete_manual_dns01()


@router.post("/tls/letsencrypt-dns/cancel")
async def wizard_manual_dns_cancel(request: Request) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    tls.cancel_manual_dns01()
    return {"ok": True}


@router.post("/tls/custom")
async def wizard_upload_custom_cert(request: Request, body: CustomCertUploadRequest) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    return tls.save_custom_cert(body.cert_pem, body.key_pem)


@router.post("/tls/local-ca")
async def wizard_use_local_ca(request: Request) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    tls.ensure_local_ca_cert()
    save_settings(request.app.state.settings, {"tls_mode": "local_ca", "wizard_completed": True})
    return {"ok": True, "mode": "local_ca", "ca_download_url": "/api/wizard/ca.crt"}


@router.post("/complete")
async def wizard_complete(request: Request, body: CompleteWizardRequest) -> dict[str, Any]:
    settings = request.app.state.settings
    updates: dict[str, Any] = {
        "wizard_completed": True,
        "tls_mode": body.tls_mode or settings.tls_mode,
    }
    if body.media_server:
        updates["media_server"] = body.media_server
    if body.media_server_url:
        try:
            updates["media_server_url"] = validate_media_server_url(body.media_server_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if body.media_server_key:
        updates["media_server_key"] = body.media_server_key
    if body.media_path_map:
        updates["media_path_map"] = body.media_path_map

    save_settings(settings, updates)
    request.app.state.media_server._cached_user_id = None
    return {"ok": True, "settings": settings.to_public_dict()}
