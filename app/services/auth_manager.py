"""Zero-dependency SQLite authentication manager, session store, and rate limiter.

Supports three authentication modes:
  - ``media_server``: Per-user pass-through login via Emby/Jellyfin AuthenticateByName.
  - ``local_sqlite``: Local username/password accounts in /config/vrpossible.db.
  - ``pin``: PIN-only gate (no username) with optional Remember Me persistence.

All passwords and PINs are hashed with salted ``hashlib.scrypt`` (stdlib only).
All sessions are stored server-side behind an ``HttpOnly; Secure; SameSite=Strict`` cookie.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config import Settings, is_reset_auth_requested, save_settings

logger = logging.getLogger("vrpossible.auth")

SESSION_COOKIE_NAME = "vrpossible_session"
SESSION_TTL_SHORT_SECONDS = 12 * 3600  # 12 hours (browser-session cookie)
SESSION_TTL_REMEMBER_SECONDS = 30 * 24 * 3600  # 30 days (Remember me)

RATE_LIMIT_MAX_FAILURES = 5
RATE_LIMIT_WINDOW_SECONDS = 300
RATE_LIMIT_LOCKOUT_SECONDS = 60


@dataclass
class AuthSession:
    token_hash: str
    auth_mode: str
    username: str
    role: str
    media_user_id: str = ""
    media_access_token: str = ""
    remember_me: bool = False
    expires_at: int = 0


def _hash_secret(secret: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(secret.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def _verify_secret(secret: str, stored: str) -> bool:
    try:
        scheme, salt_hex, hash_hex = stored.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        dk = hashlib.scrypt(secret.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected))
        return hmac.compare_digest(dk, expected)
    except Exception:
        return False


def _hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class AuthManager:
    """Manages SQLite users, PINs, server-side sessions, and per-IP rate limiting."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db_path: Path = settings.auth_db_path
        self._failures: dict[str, list[float]] = {}
        self._lockouts: dict[str, float] = {}
        self.reset_auth_triggered: bool = False
        self._init_db()
        if is_reset_auth_requested():
            self.force_reset_auth()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS pin_config (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    pin_hash TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    auth_mode TEXT NOT NULL,
                    username TEXT NOT NULL,
                    role TEXT NOT NULL,
                    media_user_id TEXT NOT NULL DEFAULT '',
                    media_access_token TEXT NOT NULL DEFAULT '',
                    remember_me INTEGER NOT NULL DEFAULT 0,
                    expires_at INTEGER NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS favorites (
                    owner_key TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    item_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    PRIMARY KEY (owner_key, item_id)
                );
                CREATE TABLE IF NOT EXISTS resume_positions (
                    owner_key TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    position_seconds REAL NOT NULL,
                    duration_seconds REAL NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY (owner_key, item_id)
                );
                """
            )
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    def force_reset_auth(self) -> None:
        """Emergency recovery triggered ONLY when RESET_AUTH=true is explicitly set."""
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions")
            conn.execute("DELETE FROM users")
            conn.execute("DELETE FROM pin_config")
        save_settings(
            self.settings,
            {
                "auth_mode": "none",
                "suppress_no_auth_warning": False,
            },
        )
        self._failures.clear()
        self._lockouts.clear()
        self.reset_auth_triggered = True
        logger.warning(
            "RESET_AUTH=true detected! All authentication users, PINs, and sessions have been wiped "
            "and auth_mode reset to 'none'. REMOVE RESET_AUTH from your container environment immediately "
            "or auth will be wiped again on the next restart!"
        )

    # --- Per-IP Rate Limiting ---

    def check_rate_limit(self, client_ip: str) -> int:
        """Return remaining lockout seconds (0 if allowed)."""
        now = time.time()
        locked_until = self._lockouts.get(client_ip, 0.0)
        if locked_until > now:
            return max(1, int(locked_until - now))
        if locked_until:
            self._lockouts.pop(client_ip, None)
        return 0

    def record_failure(self, client_ip: str) -> int:
        """Record a failed login attempt; returns lockout seconds if threshold exceeded."""
        now = time.time()
        cutoff = now - RATE_LIMIT_WINDOW_SECONDS
        recent = [t for t in self._failures.get(client_ip, []) if t >= cutoff]
        recent.append(now)
        self._failures[client_ip] = recent
        if len(recent) >= RATE_LIMIT_MAX_FAILURES:
            self._lockouts[client_ip] = now + RATE_LIMIT_LOCKOUT_SECONDS
            self._failures[client_ip] = []
            return RATE_LIMIT_LOCKOUT_SECONDS
        return 0

    def clear_failures(self, client_ip: str) -> None:
        self._failures.pop(client_ip, None)
        self._lockouts.pop(client_ip, None)

    # --- Local SQLite Users ---

    def has_local_users(self) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
            return bool(row and row["cnt"] > 0)

    def list_local_users(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, username, role, created_at FROM users ORDER BY id ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def create_local_user(self, username: str, password: str, role: str = "user") -> dict[str, Any]:
        clean_user = username.strip()
        if len(clean_user) < 2 or len(clean_user) > 64:
            raise ValueError("Username must be between 2 and 64 characters")
        if len(password) < 6:
            raise ValueError("Password must be at least 6 characters")
        clean_role = "admin" if role == "admin" else "user"
        pw_hash = _hash_secret(password)
        now = int(time.time())
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
                    (clean_user, pw_hash, clean_role, now),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"User '{clean_user}' already exists") from exc
        return {"username": clean_user, "role": clean_role, "created_at": now}

    def delete_local_user(self, username: str) -> bool:
        clean_user = username.strip()
        with self._connect() as conn:
            row = conn.execute("SELECT role FROM users WHERE username = ?", (clean_user,)).fetchone()
            if not row:
                return False
            if row["role"] == "admin":
                cnt = conn.execute("SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin'").fetchone()["cnt"]
                if cnt <= 1:
                    raise ValueError("Cannot delete the last admin account")
            conn.execute("DELETE FROM users WHERE username = ?", (clean_user,))
            conn.execute("DELETE FROM sessions WHERE username = ? AND auth_mode = 'local_sqlite'", (clean_user,))
            return True

    def verify_local_user(self, username: str, password: str) -> dict[str, Any] | None:
        clean_user = username.strip()
        if not clean_user or not password:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT username, password_hash, role FROM users WHERE username = ?",
                (clean_user,),
            ).fetchone()
        if not row or not _verify_secret(password, row["password_hash"]):
            return None
        return {"username": row["username"], "role": row["role"]}

    # --- PIN Auth ---

    def has_pin(self) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT 1 FROM pin_config WHERE id = 1").fetchone()
            return row is not None

    def set_pin(self, pin: str) -> None:
        clean_pin = pin.strip()
        if len(clean_pin) < 4 or len(clean_pin) > 32:
            raise ValueError("PIN must be between 4 and 32 characters")
        pin_hash = _hash_secret(clean_pin)
        now = int(time.time())
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO pin_config (id, pin_hash, updated_at) VALUES (1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET pin_hash = excluded.pin_hash, updated_at = excluded.updated_at",
                (pin_hash, now),
            )

    def verify_pin(self, pin: str) -> bool:
        clean_pin = pin.strip()
        if not clean_pin:
            return False
        with self._connect() as conn:
            row = conn.execute("SELECT pin_hash FROM pin_config WHERE id = 1").fetchone()
        return bool(row and _verify_secret(clean_pin, row["pin_hash"]))

    # --- Sessions ---

    def create_session(
        self,
        *,
        auth_mode: str,
        username: str,
        role: str,
        remember_me: bool = False,
        media_user_id: str = "",
        media_access_token: str = "",
    ) -> tuple[str, int]:
        """Create a server-side session and return ``(raw_token, max_age_seconds)``."""
        allow_remember = bool(remember_me and self.settings.auth_allow_remember_me)
        ttl = SESSION_TTL_REMEMBER_SECONDS if allow_remember else SESSION_TTL_SHORT_SECONDS
        now = int(time.time())
        expires_at = now + ttl
        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_session_token(raw_token)
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
            conn.execute(
                """
                INSERT INTO sessions (
                    token_hash, auth_mode, username, role,
                    media_user_id, media_access_token, remember_me, expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    token_hash,
                    auth_mode,
                    username,
                    role,
                    media_user_id,
                    media_access_token,
                    1 if allow_remember else 0,
                    expires_at,
                    now,
                ),
            )
        return raw_token, (ttl if allow_remember else 0)

    def get_session(self, raw_token: str | None) -> AuthSession | None:
        if not raw_token:
            return None
        token_hash = _hash_session_token(raw_token)
        now = int(time.time())
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE token_hash = ? AND expires_at > ?",
                (token_hash, now),
            ).fetchone()
        if not row:
            return None
        # Only accept sessions matching the currently active auth mode
        if row["auth_mode"] != self.settings.auth_mode:
            return None
        return AuthSession(
            token_hash=row["token_hash"],
            auth_mode=row["auth_mode"],
            username=row["username"],
            role=row["role"],
            media_user_id=row["media_user_id"],
            media_access_token=row["media_access_token"],
            remember_me=bool(row["remember_me"]),
            expires_at=int(row["expires_at"]),
        )

    def revoke_session(self, raw_token: str | None) -> None:
        if not raw_token:
            return
        token_hash = _hash_session_token(raw_token)
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def revoke_all_sessions(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions")

    # --- Server-Side VRPossible Favorites (stored in /config/vrpossible.db, independent of Emby/Jellyfin) ---

    def list_favorites(self, owner_key: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT item_json, created_at FROM favorites WHERE owner_key = ? ORDER BY created_at DESC",
                (owner_key,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                item = json.loads(row["item_json"])
                if isinstance(item, dict):
                    item["_favoritedAt"] = int(row["created_at"])
                    out.append(item)
            except Exception:
                continue
        return out

    def add_favorite(self, owner_key: str, item_id: str, item: dict[str, Any]) -> None:
        now = int(time.time())
        clean_item = {k: v for k, v in item.items() if not k.startswith("_")}
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO favorites (owner_key, item_id, item_json, created_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(owner_key, item_id) DO UPDATE SET item_json = excluded.item_json, created_at = excluded.created_at",
                (owner_key, item_id, json.dumps(clean_item), now),
            )

    def remove_favorite(self, owner_key: str, item_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM favorites WHERE owner_key = ? AND item_id = ?",
                (owner_key, item_id),
            )
            return cur.rowcount > 0

    # --- Server-Side Playback Resume Positions (local /media + fallback for Emby/Jellyfin) ---

    def get_resume_map(self, owner_key: str) -> dict[str, float]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT item_id, position_seconds FROM resume_positions WHERE owner_key = ?",
                (owner_key,),
            ).fetchall()
        return {str(row["item_id"]): float(row["position_seconds"]) for row in rows}

    def save_resume_position(
        self,
        owner_key: str,
        item_id: str,
        position_seconds: float,
        duration_seconds: float = 0.0,
    ) -> None:
        pos = max(0.0, float(position_seconds or 0.0))
        dur = max(0.0, float(duration_seconds or 0.0))
        if pos < 5.0 or (dur > 30.0 and pos >= dur * 0.96):
            with self._connect() as conn:
                conn.execute(
                    "DELETE FROM resume_positions WHERE owner_key = ? AND item_id = ?",
                    (owner_key, item_id),
                )
            return
        now = int(time.time())
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO resume_positions (owner_key, item_id, position_seconds, duration_seconds, updated_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(owner_key, item_id) DO UPDATE SET "
                "position_seconds = excluded.position_seconds, "
                "duration_seconds = excluded.duration_seconds, "
                "updated_at = excluded.updated_at",
                (owner_key, item_id, round(pos, 2), round(dur, 2), now),
            )

    # --- Helpers ---

    def should_show_unprotected_warning(self, media_server_configured: bool, media_mount_available: bool) -> bool:
        if self.settings.auth_mode != "none":
            return False
        if self.settings.suppress_no_auth_warning:
            return False
        return bool(media_server_configured or media_mount_available)
