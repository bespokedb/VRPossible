"""Authentication API router: status, login, logout, 3-mode wizard setup, and SQLite user management."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from app.config import save_settings
from app.services.auth_manager import SESSION_COOKIE_NAME, AuthManager, AuthSession
from app.services.media_server import MediaServerClient

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    settings = request.app.state.settings
    if settings.traefik_enabled:
        xff = request.headers.get("x-forwarded-for", "").strip()
        if xff:
            return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _set_session_cookie(response: Response, request: Request, raw_token: str, max_age: int) -> None:
    is_secure = (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").strip().lower() == "https"
    )
    kwargs: dict[str, Any] = {
        "key": SESSION_COOKIE_NAME,
        "value": raw_token,
        "httponly": True,
        "secure": is_secure,
        "samesite": "strict",
        "path": "/",
    }
    if max_age > 0:
        kwargs["max_age"] = max_age
    response.set_cookie(**kwargs)


def _require_admin_if_auth_enabled(request: Request) -> AuthSession | None:
    settings = request.app.state.settings
    if settings.auth_mode == "none":
        return None
    auth: AuthManager = request.app.state.auth_manager
    session = auth.get_session(request.cookies.get(SESSION_COOKIE_NAME))
    if not session:
        raise HTTPException(status_code=401, detail="Authentication required")
    if settings.auth_mode in {"local_sqlite", "media_server"} and session.role != "admin":
        raise HTTPException(status_code=403, detail="Administrator privileges required")
    return session


class LoginRequest(BaseModel):
    username: str = ""
    password: str = ""
    pin: str = ""
    remember_me: bool = False


class AuthSetupRequest(BaseModel):
    auth_mode: str  # none | media_server | local_sqlite | pin
    protect_local_media: bool = True
    allow_remember_me: bool = True
    admin_username: str = ""
    admin_password: str = ""
    pin: str = ""


class CreateUserRequest(BaseModel):
    username: str
    password: str
    role: str = "user"


@router.get("/status")
async def auth_status(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    auth: AuthManager = request.app.state.auth_manager
    media: MediaServerClient = request.app.state.media_server
    session = auth.get_session(request.cookies.get(SESSION_COOKIE_NAME))
    media_mount = settings.media_path.is_dir()

    return {
        "auth_mode": settings.auth_mode,
        "authenticated": settings.auth_mode == "none" or session is not None,
        "username": session.username if session else "",
        "role": session.role if session else "",
        "protect_local_media": settings.auth_protect_local_media,
        "allow_remember_me": settings.auth_allow_remember_me,
        "media_server_configured": media.has_server_url,
        "media_server_type": media.server_type,
        "has_local_users": auth.has_local_users(),
        "has_pin": auth.has_pin(),
        "reset_auth_active": auth.reset_auth_triggered,
        "suppress_no_auth_warning": settings.suppress_no_auth_warning,
        "warning_required": auth.should_show_unprotected_warning(
            media_server_configured=media.is_configured or media.has_server_url,
            media_mount_available=media_mount,
        ),
    }


@router.post("/login")
async def auth_login(request: Request, response: Response, body: LoginRequest) -> dict[str, Any]:
    settings = request.app.state.settings
    auth: AuthManager = request.app.state.auth_manager
    media: MediaServerClient = request.app.state.media_server
    mode = settings.auth_mode

    if mode == "none":
        return {"ok": True, "auth_mode": "none", "authenticated": True}

    client_ip = _client_ip(request)
    lockout_sec = auth.check_rate_limit(client_ip)
    if lockout_sec > 0:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed attempts. Try again in {lockout_sec}s.",
            headers={"Retry-After": str(lockout_sec)},
        )

    username = ""
    role = "user"
    media_user_id = ""
    media_access_token = ""

    if mode == "pin":
        if not auth.verify_pin(body.pin):
            locked = auth.record_failure(client_ip)
            if locked > 0:
                raise HTTPException(
                    status_code=429,
                    detail=f"Too many failed attempts. Locked for {locked}s.",
                    headers={"Retry-After": str(locked)},
                )
            raise HTTPException(status_code=401, detail="Invalid PIN")
        username = "PIN"
        role = "admin"

    elif mode == "local_sqlite":
        user = auth.verify_local_user(body.username, body.password)
        if not user:
            locked = auth.record_failure(client_ip)
            if locked > 0:
                raise HTTPException(
                    status_code=429,
                    detail=f"Too many failed attempts. Locked for {locked}s.",
                    headers={"Retry-After": str(locked)},
                )
            raise HTTPException(status_code=401, detail="Invalid username or password")
        username = user["username"]
        role = user["role"]

    elif mode == "media_server":
        if not media.has_server_url:
            raise HTTPException(status_code=503, detail="Media server URL is not configured")
        try:
            res = await media.authenticate_by_name(body.username, body.password)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Media server authentication error: {exc}") from exc
        if not res:
            locked = auth.record_failure(client_ip)
            if locked > 0:
                raise HTTPException(
                    status_code=429,
                    detail=f"Too many failed attempts. Locked for {locked}s.",
                    headers={"Retry-After": str(locked)},
                )
            raise HTTPException(status_code=401, detail="Invalid media server username or password")
        username = res["username"]
        role = res["role"]
        media_user_id = res["user_id"]
        media_access_token = res["access_token"]
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported auth mode: {mode}")

    auth.clear_failures(client_ip)
    raw_token, max_age = auth.create_session(
        auth_mode=mode,
        username=username,
        role=role,
        remember_me=body.remember_me,
        media_user_id=media_user_id,
        media_access_token=media_access_token,
    )
    _set_session_cookie(response, request, raw_token, max_age)
    return {
        "ok": True,
        "auth_mode": mode,
        "authenticated": True,
        "username": username,
        "role": role,
    }


@router.post("/logout")
async def auth_logout(request: Request, response: Response) -> dict[str, Any]:
    auth: AuthManager = request.app.state.auth_manager
    auth.revoke_session(request.cookies.get(SESSION_COOKIE_NAME))
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"ok": True, "authenticated": False}


@router.post("/dismiss-warning")
async def dismiss_auth_warning(request: Request) -> dict[str, Any]:
    _require_admin_if_auth_enabled(request)
    settings = request.app.state.settings
    save_settings(settings, {"suppress_no_auth_warning": True})
    return {"ok": True, "suppress_no_auth_warning": True}


@router.post("/setup")
async def setup_auth(request: Request, response: Response, body: AuthSetupRequest) -> dict[str, Any]:
    _require_admin_if_auth_enabled(request)
    settings = request.app.state.settings
    auth: AuthManager = request.app.state.auth_manager
    media: MediaServerClient = request.app.state.media_server

    mode = (body.auth_mode or "none").strip().lower()
    if mode not in {"none", "media_server", "local_sqlite", "pin"}:
        raise HTTPException(status_code=400, detail="Invalid auth_mode")

    if mode == "media_server" and not media.has_server_url:
        raise HTTPException(
            status_code=400,
            detail="Configure Emby or Jellyfin in Settings before enabling Media Server authentication.",
        )

    created_admin_username = ""
    if mode == "local_sqlite":
        if body.admin_username.strip() or not auth.has_local_users():
            try:
                user = auth.create_local_user(body.admin_username, body.admin_password, role="admin")
                created_admin_username = user["username"]
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    if mode == "pin":
        if body.pin.strip() or not auth.has_pin():
            try:
                auth.set_pin(body.pin)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    auth.revoke_all_sessions()
    save_settings(
        settings,
        {
            "auth_mode": mode,
            "auth_protect_local_media": bool(body.protect_local_media),
            "auth_allow_remember_me": bool(body.allow_remember_me),
            "suppress_no_auth_warning": True,
        },
    )

    # Auto-sign in the administrator for SQLite/PIN setup so they aren't immediately kicked out
    if mode == "local_sqlite" and created_admin_username:
        raw_token, max_age = auth.create_session(
            auth_mode="local_sqlite",
            username=created_admin_username,
            role="admin",
            remember_me=False,
        )
        _set_session_cookie(response, request, raw_token, max_age)
    elif mode == "pin":
        raw_token, max_age = auth.create_session(
            auth_mode="pin",
            username="PIN",
            role="admin",
            remember_me=False,
        )
        _set_session_cookie(response, request, raw_token, max_age)
    else:
        response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")

    return {
        "ok": True,
        "auth_mode": mode,
        "requires_login": mode == "media_server",
        "protect_local_media": settings.auth_protect_local_media,
        "allow_remember_me": settings.auth_allow_remember_me,
    }


@router.get("/users")
async def list_users(request: Request) -> dict[str, Any]:
    _require_admin_if_auth_enabled(request)
    auth: AuthManager = request.app.state.auth_manager
    return {"users": auth.list_local_users()}


@router.post("/users")
async def add_user(request: Request, body: CreateUserRequest) -> dict[str, Any]:
    _require_admin_if_auth_enabled(request)
    auth: AuthManager = request.app.state.auth_manager
    try:
        user = auth.create_local_user(body.username, body.password, role=body.role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "user": user}


@router.delete("/users/{username}")
async def remove_user(request: Request, username: str) -> dict[str, Any]:
    _require_admin_if_auth_enabled(request)
    auth: AuthManager = request.app.state.auth_manager
    try:
        deleted = auth.delete_local_user(username)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="User not found")
    return {"ok": True, "deleted": username}
