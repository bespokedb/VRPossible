"""Configuration management for VRPossible.

All Unraid template environment variables default to blank/safe values while
persisting interactive wizard/settings edits in /config/settings.json.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


def _env_str(name: str, default: str = "") -> str:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip()


def _env_bool(name: str, default: bool = False) -> bool:
    val = os.environ.get(name)
    if val is None or val.strip() == "":
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    val = os.environ.get(name)
    if val is None or val.strip() == "":
        return default
    try:
        return int(val.strip())
    except ValueError:
        return default


@dataclass
class Settings:
    # Host NAS Platform (generic | unraid | truenas | zimaos)
    platform: str = "generic"

    # Paths
    config_dir: str = "/config"
    media_dir: str = "/media"

    # Ports (Port 80 is 100% OFF unless Traefik proxy mode is enabled; LE HTTP-01 binds ephemerally via certbot --standalone)
    frontend_https_port: int = 443
    http_port: int = 80
    traefik_enabled: bool = False

    # Generic Media Server (Emby or Jellyfin)
    media_server: str = ""  # "Emby" or "Jellyfin"
    media_server_url: str = ""
    media_server_key: str = ""
    media_path_map: str = ""  # e.g. "/data/vr:/media/vr"

    # TLS / Let's Encrypt / DigitalOcean
    tls_mode: str = "auto"  # auto | digitalocean | letsencrypt_http | letsencrypt_dns | custom | local_ca | traefik
    tls_domain: str = ""
    letsencrypt_email: str = ""
    do_api_token: str = ""
    letsencrypt_staging: bool = False
    letsencrypt_auto_renew: bool = True

    # Wizard & UI defaults
    wizard_completed: bool = False
    default_hardware_profile: str = "auto"
    enable_webxr: bool = False

    # Authentication & Access Control (none | media_server | local_sqlite | pin)
    auth_mode: str = "none"
    auth_protect_local_media: bool = True
    auth_allow_remember_me: bool = True
    suppress_no_auth_warning: bool = False

    env_overrides: list[str] = field(default_factory=list)

    @property
    def config_path(self) -> Path:
        return Path(self.config_dir)

    @property
    def media_path(self) -> Path:
        return Path(self.media_dir)

    @property
    def certs_dir(self) -> Path:
        return self.config_path / "certs"

    @property
    def settings_file(self) -> Path:
        return self.config_path / "settings.json"

    @property
    def auth_db_path(self) -> Path:
        return self.config_path / "vrpossible.db"

    @property
    def http_listener_enabled(self) -> bool:
        """Port 80 listener is ONLY bound when Traefik proxy mode is explicitly enabled.

        Outside Traefik mode, port 80 remains completely closed (no redirect server).
        Let's Encrypt HTTP-01 uses certbot --standalone to bind port 80 only for the
        seconds of the ACME challenge and shuts it down immediately once issued.
        """
        if self.http_port <= 0:
            return False
        return self.traefik_enabled or self.tls_mode.strip().lower() == "traefik"

    @property
    def normalized_media_server(self) -> str:
        val = (self.media_server or "").strip().lower()
        if val in {"emby", "jellyfin"}:
            return val
        return ""

    def parsed_path_maps(self) -> list[tuple[str, str]]:
        """Parse MEDIA_PATH_MAP entries like '/data/vr:/media/vr,/mnt/media:/media'."""
        raw = (self.media_path_map or "").strip()
        if not raw:
            return []
        pairs: list[tuple[str, str]] = []
        for raw_entry in raw.split(","):
            entry = raw_entry.strip()
            if not entry or ":" not in entry:
                continue
            remote_prefix, local_prefix = entry.split(":", 1)
            remote_prefix = remote_prefix.strip().rstrip("/")
            local_prefix = local_prefix.strip().rstrip("/")
            if remote_prefix and local_prefix:
                pairs.append((remote_prefix, local_prefix))
        return pairs

    def to_public_dict(self) -> dict[str, Any]:
        """Return settings safe for sending to the browser (secrets redacted)."""
        data = asdict(self)
        data["has_media_server_key"] = bool(self.media_server_key)
        data["has_do_api_token"] = bool(self.do_api_token)
        data["media_server_key"] = ""
        data["do_api_token"] = ""
        data["http_listener_enabled"] = self.http_listener_enabled
        data["normalized_media_server"] = self.normalized_media_server
        return data


ENV_FIELD_MAP: dict[str, tuple[str, str]] = {
    "platform": ("PLATFORM", "str"),
    "config_dir": ("CONFIG_DIR", "str"),
    "media_dir": ("MEDIA_DIR", "str"),
    "frontend_https_port": ("FRONTEND_HTTPS_PORT", "int"),
    "http_port": ("HTTP_PORT", "int"),
    "traefik_enabled": ("TRAEFIK_ENABLED", "bool"),
    "media_server": ("MEDIA_SERVER", "str"),
    "media_server_url": ("MEDIA_SERVER_URL", "str"),
    "media_server_key": ("MEDIA_SERVER_KEY", "str"),
    "media_path_map": ("MEDIA_PATH_MAP", "str"),
    "tls_mode": ("TLS_MODE", "str"),
    "tls_domain": ("TLS_DOMAIN", "str"),
    "letsencrypt_email": ("LETSENCRYPT_EMAIL", "str"),
    "do_api_token": ("DO_API_TOKEN", "str"),
    "letsencrypt_staging": ("LETSENCRYPT_STAGING", "bool"),
    "letsencrypt_auto_renew": ("LETSENCRYPT_AUTO_RENEW", "bool"),
    "default_hardware_profile": ("DEFAULT_HARDWARE_PROFILE", "str"),
    "enable_webxr": ("ENABLE_WEBXR", "bool"),
}

PERSISTABLE_FIELDS = {
    "media_server",
    "media_server_url",
    "media_server_key",
    "media_path_map",
    "tls_mode",
    "tls_domain",
    "letsencrypt_email",
    "do_api_token",
    "letsencrypt_staging",
    "letsencrypt_auto_renew",
    "wizard_completed",
    "default_hardware_profile",
    "enable_webxr",
    "auth_mode",
    "auth_protect_local_media",
    "auth_allow_remember_me",
    "suppress_no_auth_warning",
}


def is_reset_auth_requested() -> bool:
    """Return True if the host admin explicitly added RESET_AUTH=true to force-reset auth."""
    return _env_bool("RESET_AUTH", False)


def load_settings(config_dir: str | None = None) -> Settings:
    """Load settings merging defaults -> Docker env vars -> saved /config/settings.json.

    Docker environment variables seed initial configuration on first boot and always
    control infrastructure fields (ports, paths, platform, TRAEFIK_ENABLED). Once a
    user edits and saves a persistable setting in the Web UI (/config/settings.json),
    the saved UI value takes precedence across container restarts.
    """
    resolved_config_dir = config_dir or _env_str("CONFIG_DIR", "/config")
    settings = Settings(config_dir=resolved_config_dir)

    env_overrides: list[str] = []
    for field_name, (env_name, kind) in ENV_FIELD_MAP.items():
        raw_val = os.environ.get(env_name)
        if raw_val is None or raw_val.strip() == "":
            continue
        env_overrides.append(field_name)
        if kind == "str":
            setattr(settings, field_name, raw_val.strip())
        elif kind == "bool":
            setattr(settings, field_name, _env_bool(env_name))
        elif kind == "int":
            setattr(settings, field_name, _env_int(env_name, getattr(settings, field_name)))

    settings_file = Path(resolved_config_dir) / "settings.json"
    if settings_file.is_file():
        try:
            persisted = json.loads(settings_file.read_text(encoding="utf-8"))
            if isinstance(persisted, dict):
                for key, value in persisted.items():
                    if key in PERSISTABLE_FIELDS and value is not None:
                        setattr(settings, key, value)
        except Exception:
            pass

    settings.env_overrides = env_overrides

    if settings.media_server_url:
        settings.media_server_url = settings.media_server_url.rstrip("/")

    return settings


def save_settings(settings: Settings, updates: dict[str, Any]) -> Settings:
    """Persist user/wizard configuration updates atomically to /config/settings.json."""
    settings.config_path.mkdir(parents=True, exist_ok=True)
    current: dict[str, Any] = {}
    if settings.settings_file.is_file():
        try:
            loaded = json.loads(settings.settings_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                current = loaded
        except Exception:
            current = {}

    for key, raw_val in updates.items():
        if key not in PERSISTABLE_FIELDS:
            continue
        if key in {"media_server_key", "do_api_token"} and raw_val == "" and not updates.get(f"clear_{key}"):
            continue
        val = raw_val
        if isinstance(val, str):
            val = val.strip()
            if key == "media_server_url":
                val = val.rstrip("/")
        current[key] = val
        setattr(settings, key, val)

    fd, tmp_path = tempfile.mkstemp(prefix=".settings.", dir=str(settings.config_path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(current, handle, indent=2)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, settings.settings_file)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    return settings
