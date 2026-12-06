"""First-Startup Wizard router: Let's Encrypt (DigitalOcean DNS-01 & Standard), Custom Cert, Local CA."""

from __future__ import annotations

import asyncio
import secrets
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.config import save_settings
from app.network import get_non_loopback_ipv4s, validate_media_server_url
from app.routers.system import is_behind_traefik
from app.tls_manager import TLSManager

router = APIRouter(prefix="/api/wizard", tags=["wizard"])

# In-memory tracker for non-blocking DigitalOcean Let's Encrypt provisioning jobs
_DO_JOBS: dict[str, dict[str, Any]] = {}


class DigitalOceanCertRequest(BaseModel):
    domain: str
    email: str
    do_api_token: str
    staging: bool = False
    propagation_seconds: int = 30
    update_dns_a_record: bool = False
    target_ip: str = ""
    async_mode: bool = False
    auto_renew: bool = True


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
    letsencrypt_auto_renew: bool | None = None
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


def _enrich_do_error(result: dict[str, Any]) -> dict[str, Any]:
    err = str(result.get("error") or "")
    if "You are not authorized to perform this operation" in err or "403" in err:
        result["error"] = (
            f"{err}\n\nHint: Your DigitalOcean API token lacks DNS Write permissions. "
            "Create a token with Full Access (Read+Write) or Custom Scopes: "
            "domain:read, domain:create, domain:update, domain:delete."
        )
    return result


def _try_hot_reload_tls(app: Any, result: dict[str, Any]) -> dict[str, Any]:
    reload_fn = getattr(getattr(app, "state", None), "reload_tls", None)
    if callable(reload_fn):
        try:
            info = reload_fn()
            result["hot_reloaded"] = True
            result["restart_required"] = False
            result["active_tls"] = info
            return result
        except Exception as exc:
            result["hot_reloaded"] = False
            result["hot_reload_error"] = str(exc)
    return result


async def _run_do_provision(
    app: Any,
    tls: TLSManager,
    body: DigitalOceanCertRequest,
) -> dict[str, Any]:
    try:
        dns_result: dict[str, Any] | None = None
        if body.update_dns_a_record:
            target_ip = body.target_ip.strip()
            if not target_ip:
                return {"ok": False, "error": "Target IP is required when updating the DigitalOcean A record"}
            dns_result = await tls.upsert_digitalocean_a_record(body.domain, body.do_api_token, target_ip)
            if not dns_result.get("ok"):
                return _enrich_do_error(dns_result)

        result = await asyncio.to_thread(
            tls.provision_digitalocean_sync,
            body.domain,
            body.email,
            body.do_api_token,
            body.propagation_seconds,
            body.staging,
            body.auto_renew,
        )
        if not result.get("ok"):
            result = _enrich_do_error(result)
        else:
            result = _try_hot_reload_tls(app, result)
        if dns_result:
            result["dns_record"] = dns_result
        return result
    except Exception as exc:
        return {"ok": False, "error": f"Server error ({type(exc).__name__}): {exc}"}


@router.get("/tls/digitalocean/status/{job_id}")
async def wizard_provision_digitalocean_status(job_id: str) -> dict[str, Any]:
    job = _DO_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Provisioning job not found")
    elapsed = round(time.monotonic() - job["started"], 1)
    if not job["done"]:
        return {"ok": True, "pending": True, "done": False, "job_id": job_id, "elapsed_seconds": elapsed}
    res = dict(job["result"] or {"ok": False, "error": "Unknown job failure"})
    res["done"] = True
    res["pending"] = False
    res["job_id"] = job_id
    res["elapsed_seconds"] = elapsed
    return res


@router.post("/tls/digitalocean")
async def wizard_provision_digitalocean(request: Request, body: DigitalOceanCertRequest) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager

    if body.async_mode:
        if len(_DO_JOBS) >= 10:
            oldest = next(iter(_DO_JOBS))
            _DO_JOBS.pop(oldest, None)
        job_id = secrets.token_hex(8)
        _DO_JOBS[job_id] = {"started": time.monotonic(), "done": False, "result": None}

        async def _bg() -> None:
            res = await _run_do_provision(request.app, tls, body)
            _DO_JOBS[job_id]["result"] = res
            _DO_JOBS[job_id]["done"] = True

        asyncio.create_task(_bg())
        return {"ok": True, "pending": True, "done": False, "job_id": job_id}

    return await _run_do_provision(request.app, tls, body)


@router.post("/tls/letsencrypt-http")
async def wizard_provision_http01(request: Request, body: StandardHttpCertRequest) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    res = await asyncio.to_thread(
        tls.provision_letsencrypt_http01_sync,
        body.domain,
        body.email,
        body.staging,
    )
    if res.get("ok"):
        res = _try_hot_reload_tls(request.app, res)
    return res


@router.post("/tls/letsencrypt-dns/start")
async def wizard_manual_dns_start(request: Request, body: ManualDnsStartRequest) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    return await tls.start_manual_dns01(body.domain, body.email, body.staging)


@router.post("/tls/letsencrypt-dns/verify")
async def wizard_manual_dns_verify(request: Request) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    res = await tls.complete_manual_dns01()
    if res.get("ok"):
        res = _try_hot_reload_tls(request.app, res)
    return res


@router.post("/tls/letsencrypt-dns/cancel")
async def wizard_manual_dns_cancel(request: Request) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    tls.cancel_manual_dns01()
    return {"ok": True}


@router.post("/tls/custom")
async def wizard_upload_custom_cert(request: Request, body: CustomCertUploadRequest) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    res = tls.save_custom_cert(body.cert_pem, body.key_pem)
    if res.get("ok"):
        res = _try_hot_reload_tls(request.app, res)
    return res


@router.post("/tls/local-ca")
async def wizard_use_local_ca(request: Request) -> dict[str, Any]:
    tls: TLSManager = request.app.state.tls_manager
    tls.ensure_local_ca_cert()
    save_settings(request.app.state.settings, {"tls_mode": "local_ca", "wizard_completed": True})
    res: dict[str, Any] = {"ok": True, "mode": "local_ca", "ca_download_url": "/api/wizard/ca.crt"}
    return _try_hot_reload_tls(request.app, res)


@router.post("/complete")
async def wizard_complete(request: Request, body: CompleteWizardRequest) -> dict[str, Any]:
    settings = request.app.state.settings
    updates: dict[str, Any] = {
        "wizard_completed": True,
        "tls_mode": body.tls_mode or settings.tls_mode,
    }
    if body.letsencrypt_auto_renew is not None:
        updates["letsencrypt_auto_renew"] = body.letsencrypt_auto_renew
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
