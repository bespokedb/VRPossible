"""Container network helpers, IP discovery (for TLS SANs/DO DNS), and Media Server HTTP client."""

from __future__ import annotations

import json
import re
import socket
import subprocess
import time
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import Settings


@dataclass
class NetworkInterface:
    name: str
    state: str
    ipv4: list[str]
    ipv6: list[str]
    is_loopback: bool = False


def list_interfaces() -> list[NetworkInterface]:
    """Enumerate container/host network interfaces for TLS SAN generation and diagnostics."""
    try:
        proc = subprocess.run(
            ["ip", "-j", "addr", "show"],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )
        raw = json.loads(proc.stdout)
        results: list[NetworkInterface] = []
        for entry in raw:
            name = entry.get("ifname", "")
            state = entry.get("operstate", "UNKNOWN")
            flags = set(entry.get("flags", []))
            is_lo = "LOOPBACK" in flags or name == "lo"
            ipv4: list[str] = []
            ipv6: list[str] = []
            for addr in entry.get("addr_info", []):
                local = addr.get("local")
                family = addr.get("family")
                if not local:
                    continue
                if family == "inet":
                    ipv4.append(local)
                elif family == "inet6" and not local.startswith("fe80:"):
                    ipv6.append(local)
            results.append(NetworkInterface(name=name, state=state, ipv4=ipv4, ipv6=ipv6, is_loopback=is_lo))
        if results:
            return results
    except Exception:
        pass

    try:
        proc = subprocess.run(
            ["ifconfig"],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )
        results = []
        current_name = ""
        current_ipv4: list[str] = []
        current_ipv6: list[str] = []
        current_state = "UP"
        current_lo = False

        def flush() -> None:
            if current_name:
                results.append(
                    NetworkInterface(
                        name=current_name,
                        state=current_state,
                        ipv4=list(current_ipv4),
                        ipv6=list(current_ipv6),
                        is_loopback=current_lo,
                    )
                )

        for line in proc.stdout.splitlines():
            hdr = re.match(r"^([A-Za-z0-9_.:-]+):\s+flags=\d+<([^>]*)>", line)
            if hdr:
                flush()
                current_name = hdr.group(1)
                flag_str = hdr.group(2)
                current_state = "UP" if "UP" in flag_str else "DOWN"
                current_lo = "LOOPBACK" in flag_str or current_name.startswith("lo")
                current_ipv4 = []
                current_ipv6 = []
                continue
            m4 = re.search(r"\binet\s+(\d+\.\d+\.\d+\.\d+)\b", line)
            if m4:
                current_ipv4.append(m4.group(1))
            m6 = re.search(r"\binet6\s+([0-9a-fA-F:]+)", line)
            if m6 and not m6.group(1).lower().startswith("fe80:"):
                current_ipv6.append(m6.group(1))
        flush()
        if results:
            return results
    except Exception:
        pass

    fallback_ips: list[str] = []
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            fallback_ips.append(ip)
    except Exception:
        pass
    return [NetworkInterface(name="eth0", state="UP", ipv4=fallback_ips or ["127.0.0.1"], ipv6=[], is_loopback=False)]


def get_non_loopback_ipv4s() -> list[str]:
    ips: list[str] = []
    for nic in list_interfaces():
        if nic.is_loopback:
            continue
        for ip in nic.ipv4:
            if ip not in ips:
                ips.append(ip)
    return ips


def create_backend_client(
    settings: Settings,
    timeout: float = 15.0,
    verify_ssl: bool = False,
) -> httpx.AsyncClient:
    """Create an AsyncClient using Unraid/Docker's native container routing."""
    transport = httpx.AsyncHTTPTransport(verify=verify_ssl, retries=1)
    return httpx.AsyncClient(
        transport=transport,
        timeout=httpx.Timeout(timeout, connect=8.0),
        follow_redirects=True,
    )


def get_network_diagnostics(settings: Settings, behind_traefik: bool = False) -> dict[str, Any]:
    """Return container address & port status for the Settings UI."""
    interfaces = [asdict(nic) for nic in list_interfaces() if not nic.is_loopback]
    return {
        "interfaces": interfaces,
        "https_port": settings.frontend_https_port,
        "http_port": settings.http_port if settings.http_listener_enabled else None,
        "behind_traefik": behind_traefik,
        "http_port_mode": (
            "Traefik HTTPS proxy backend"
            if (behind_traefik or settings.http_listener_enabled)
            else "Disabled (HTTPS-only; ephemeral certbot --standalone only during HTTP-01)"
        ),
    }


def validate_media_server_url(raw_url: str) -> str:
    """Validate that a media server URL uses http:// or https:// with a valid host."""
    cleaned = (raw_url or "").strip().rstrip("/")
    if not cleaned:
        return ""
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise ValueError("MEDIA_SERVER_URL must not contain whitespace or control characters")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("MEDIA_SERVER_URL must be a valid http:// or https:// URL")
    return cleaned


async def test_media_server_reachability(
    settings: Settings,
    *,
    media_server: str | None = None,
    media_server_url: str | None = None,
    media_server_key: str | None = None,
) -> dict[str, Any]:
    """Probe the configured (or form-supplied) Emby/Jellyfin server and API key."""
    raw_target = media_server_url if media_server_url is not None else settings.media_server_url
    try:
        target_url = validate_media_server_url(raw_target or "")
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if not target_url:
        return {"ok": False, "error": "MEDIA_SERVER_URL is not configured"}

    raw_type = (media_server or settings.normalized_media_server or "emby").strip().lower()
    server_type = "jellyfin" if raw_type == "jellyfin" else "emby"
    prefix = "/emby" if server_type == "emby" else ""
    ping_url = f"{target_url}{prefix}/System/Info/Public"
    api_key = (media_server_key if media_server_key else settings.media_server_key or "").strip()

    t0 = time.perf_counter()
    try:
        async with create_backend_client(settings, timeout=8.0) as client:
            resp = await client.get(ping_url)
            latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            if resp.status_code >= 400:
                return {
                    "ok": False,
                    "status_code": resp.status_code,
                    "latency_ms": latency_ms,
                    "error": f"Server returned HTTP {resp.status_code} at {ping_url}",
                }
            info = {}
            if resp.headers.get("content-type", "").startswith("application/json"):
                info = resp.json()

            # If an API key is provided/saved, also verify it works against /Users
            if api_key:
                auth_headers = (
                    {
                        "Authorization": f'MediaBrowser Client="VRPossible", Device="VRPossible", DeviceId="vrpossible-web", Version="1.0.0", Token="{api_key}"',
                        "X-Emby-Token": api_key,
                        "Accept": "application/json",
                    }
                    if server_type == "jellyfin"
                    else {"X-Emby-Token": api_key, "Accept": "application/json"}
                )
                key_resp = await client.get(f"{target_url}{prefix}/Users", headers=auth_headers)
                if key_resp.status_code in {401, 403}:
                    return {
                        "ok": False,
                        "status_code": key_resp.status_code,
                        "latency_ms": latency_ms,
                        "error": f"Reachable ({info.get('ServerName') or server_type}), but API key was rejected (HTTP {key_resp.status_code})",
                    }

            return {
                "ok": True,
                "status_code": resp.status_code,
                "latency_ms": latency_ms,
                "server_name": info.get("ServerName"),
                "version": info.get("Version"),
            }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "ok": False,
            "error": str(exc),
            "latency_ms": latency_ms,
        }
