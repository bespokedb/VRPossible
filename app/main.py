"""FastAPI application factory and dual HTTPS/HTTP server launcher."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config import Settings, load_settings
from app.routers import auth, legal, library, system, wizard
from app.services.auth_manager import SESSION_COOKIE_NAME, AuthManager
from app.services.media_server import MediaServerClient
from app.tls_manager import (
    API_KEY_DNS_PROVIDERS,
    HARDENED_ECDH_CURVE,
    HARDENED_PQC_GROUPS,
    HSTS_HEADER_VALUE,
    TLSManager,
    build_hardened_ssl_context,
)

logger = logging.getLogger("vrpossible")
STATIC_DIR = Path(__file__).resolve().parent / "static"

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "media-src 'self' blob:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "worker-src 'self' blob:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'self'; "
    "upgrade-insecure-requests"
)


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or load_settings()
    tls_mgr = TLSManager(cfg)
    media_client = MediaServerClient(cfg)
    auth_mgr = AuthManager(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        renew_task: asyncio.Task[None] | None = None

        async def _renewal_loop() -> None:
            while True:
                await asyncio.sleep(12 * 3600)
                if cfg.letsencrypt_auto_renew and cfg.tls_mode in (API_KEY_DNS_PROVIDERS | {"letsencrypt_http"}):
                    try:
                        res = await asyncio.to_thread(tls_mgr.renew_if_applicable_sync)
                        logger.info("Periodic certificate renewal check: %s", res)
                        if res.get("ok") and getattr(app.state, "reload_tls", None):
                            reload_info = app.state.reload_tls()
                            logger.info("Hot-reloaded TLS certificate after renewal: %s", reload_info)
                    except Exception as exc:
                        logger.warning("Certificate renewal check error: %s", exc)

        renew_task = asyncio.create_task(_renewal_loop())

        yield

        if renew_task is not None:
            renew_task.cancel()

    app = FastAPI(
        title="VRPossible",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.tls_manager = tls_mgr
    app.state.media_server = media_client
    app.state.auth_manager = auth_mgr

    # Enforce HTTPS (or Traefik-terminated HTTPS), session auth, and HSTS + security headers.
    @app.middleware("http")
    async def https_and_security_headers(request: Request, call_next):
        scheme = request.url.scheme
        xf_proto = request.headers.get("x-forwarded-proto", "").strip().lower()
        path = request.url.path
        is_secure = scheme == "https" or xf_proto == "https"

        if not (
            is_secure
            or path.startswith("/.well-known/acme-challenge/")
            or path == "/api/system/health"
        ):
            return PlainTextResponse("HTTPS required", status_code=403)

        # Attach active session (if any) and enforce auth on protected routes
        session = auth_mgr.get_session(request.cookies.get(SESSION_COOKIE_NAME))
        request.state.auth_session = session

        if cfg.auth_mode != "none":
            requires_auth = False
            requires_admin = False
            if path.startswith("/api/library/server/"):
                requires_auth = True
            elif (
                path.startswith("/api/library/local/")
                or path.startswith("/api/library/favorites")
                or path.startswith("/api/library/resume")
            ):
                requires_auth = cfg.auth_mode != "media_server" or cfg.auth_protect_local_media
            elif path in {"/api/system/settings", "/api/system/network", "/api/system/network/test"} or path.startswith(
                "/api/wizard/"
            ):
                requires_auth = True
                requires_admin = cfg.auth_mode in {"local_sqlite", "media_server"}

            if requires_auth and session is None:
                resp = JSONResponse({"detail": "Authentication required"}, status_code=401)
                if is_secure:
                    resp.headers["Strict-Transport-Security"] = HSTS_HEADER_VALUE
                resp.headers["Cache-Control"] = "no-store"
                resp.headers["X-Content-Type-Options"] = "nosniff"
                return resp
            if requires_admin and session is not None and session.role != "admin":
                resp = JSONResponse({"detail": "Administrator privileges required"}, status_code=403)
                if is_secure:
                    resp.headers["Strict-Transport-Security"] = HSTS_HEADER_VALUE
                resp.headers["Cache-Control"] = "no-store"
                resp.headers["X-Content-Type-Options"] = "nosniff"
                return resp

        response = await call_next(request)
        if is_secure:
            response.headers["Strict-Transport-Security"] = HSTS_HEADER_VALUE
        if path != "/api/system/standalone/download":
            response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        if (
            path.startswith("/api/auth/")
            or path.startswith("/api/wizard/")
            or path.startswith("/api/library/favorites")
            or path.startswith("/api/library/resume")
            or (path.startswith("/api/system/") and path != "/api/system/standalone/download")
        ):
            response.headers.setdefault("Cache-Control", "no-store")
        elif path.startswith("/static/js/") or path.startswith("/static/css/"):
            response.headers["Cache-Control"] = "no-cache"
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        return response

    # API & Legal / .well-known routers
    app.include_router(auth.router)
    app.include_router(system.router)
    app.include_router(wizard.router)
    app.include_router(library.router)
    app.include_router(legal.router)

    # ACME HTTP-01 challenge path (used by standard Let's Encrypt HTTP-01)
    @app.get("/.well-known/acme-challenge/{token}")
    async def acme_challenge(token: str) -> PlainTextResponse:
        safe_token = Path(token).name
        challenge_file = tls_mgr.webroot_dir / ".well-known" / "acme-challenge" / safe_token
        if challenge_file.is_file():
            return PlainTextResponse(challenge_file.read_text(encoding="utf-8"))
        return PlainTextResponse("Not found", status_code=404)

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(str(STATIC_DIR / "index.html"), headers={"Cache-Control": "no-cache"})

    @app.get("/sw.js")
    async def service_worker() -> FileResponse:
        return FileResponse(
            str(STATIC_DIR / "sw.js"),
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
        )

    return app


class HardenedUvicornConfig(uvicorn.Config):
    """Uvicorn Config with SSL Labs A+ hardened SSLContext and live zero-downtime cert hot-reload."""

    def load(self) -> None:
        super().load()
        if self.ssl_certfile and self.ssl_keyfile:
            initial_ctx = build_hardened_ssl_context(Path(self.ssl_certfile), Path(self.ssl_keyfile))
            active_holder: dict[str, Any] = {"ctx": initial_ctx}

            # Build a root listener context whose SNI callback delegates every new TLS handshake
            # (both SNI hostnames and raw-IP connections) to the latest hardened SSLContext.
            root_ctx = build_hardened_ssl_context(Path(self.ssl_certfile), Path(self.ssl_keyfile))

            def _sni_callback(ssl_socket: Any, _server_name: str | None, _orig_ctx: Any) -> None:
                ssl_socket.context = active_holder["ctx"]

            root_ctx.sni_callback = _sni_callback
            self.ssl = root_ctx

            if hasattr(self.app, "state"):
                def _reload_tls() -> dict[str, Any]:
                    tls_mgr: TLSManager = self.app.state.tls_manager
                    active = tls_mgr.get_active_cert()
                    active_holder["ctx"] = build_hardened_ssl_context(active.cert_path, active.key_path)
                    logger.info(
                        "Live TLS certificate hot-reloaded (mode=%s, subject=%s, issuer=%s)",
                        active.mode,
                        active.subject,
                        active.issuer,
                    )
                    return {
                        "reloaded": True,
                        "mode": active.mode,
                        "subject": active.subject,
                        "issuer": active.issuer,
                        "domain": active.domain,
                    }

                self.app.state.reload_tls = _reload_tls


async def _serve_dual(settings: Settings) -> None:
    app = create_app(settings)
    tls_mgr: TLSManager = app.state.tls_manager
    active_cert = tls_mgr.ensure_boot_certs()

    servers: list[uvicorn.Server] = []

    # 1. Primary HTTPS Listener (strict TLS 1.3 only, ECDHE secp384r1 + AEAD, HSTS)
    https_config = HardenedUvicornConfig(
        app=app,
        host="0.0.0.0",
        port=settings.frontend_https_port,
        ssl_certfile=str(active_cert.cert_path),
        ssl_keyfile=str(active_cert.key_path),
        proxy_headers=True,
        forwarded_allow_ips="*",
        log_level="info",
    )
    servers.append(uvicorn.Server(https_config))
    logger.info(
        "VRPossible HTTPS listener ready on https://0.0.0.0:%s (TLS mode: %s, TLS 1.3 only, PQC groups: %s, HSTS enabled)",
        settings.frontend_https_port,
        active_cert.mode,
        HARDENED_PQC_GROUPS if HARDENED_PQC_GROUPS else HARDENED_ECDH_CURVE,
    )

    # 2. Internal HTTP Port 80 Listener - ONLY bound when Traefik proxy mode is enabled.
    #    Otherwise port 80 stays 100% closed (LE HTTP-01 binds ephemerally via certbot --standalone).
    if settings.http_listener_enabled:
        http_config = uvicorn.Config(
            app=app,
            host="0.0.0.0",
            port=settings.http_port,
            proxy_headers=True,
            forwarded_allow_ips="*",
            log_level="info",
        )
        servers.append(uvicorn.Server(http_config))
        logger.info(
            "VRPossible HTTP listener active on port %s (Traefik backend mode)",
            settings.http_port,
        )
    else:
        logger.info("VRPossible HTTP port %s is disabled (HTTPS-only mode)", settings.http_port)

    await asyncio.gather(*(srv.serve() for srv in servers))


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    settings = load_settings()
    asyncio.run(_serve_dual(settings))


if __name__ == "__main__":
    main()
