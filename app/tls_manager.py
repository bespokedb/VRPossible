"""TLS certificate provisioning and local Root CA management.

Handles Traefik reverse-proxy detection, DigitalOcean DNS-01 Let's Encrypt
provisioning, standard Let's Encrypt (manual DNS-01 and HTTP-01), custom PEM
certificate uploads, and a persistent local Root CA fallback.
"""

from __future__ import annotations

import asyncio
import atexit
import datetime
import ipaddress
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from app.config import Settings, save_settings
from app.network import get_non_loopback_ipv4s

HSTS_HEADER_VALUE = "max-age=63072000; includeSubDomains; preload"

# Strict TLS 1.3-only Post-Quantum Key Exchange (OpenSSL 3.5+ via docker/vrpossible-pqc.cnf):
# Prefers NIST Level 5 ML-KEM-1024 + P-384 (SecP384r1MLKEM1024), negotiates ML-KEM-768 + X25519
# (X25519MLKEM768) for modern browsers, with NO classical fallback (no P-256, no TLS 1.2).
HARDENED_PQC_GROUPS = "SecP384r1MLKEM1024:X25519MLKEM768"
HARDENED_ECDH_CURVE = "secp384r1"

# Let's Encrypt DNS-01 providers that authenticate via an API key and support unattended auto-renewal.
API_KEY_DNS_PROVIDERS = frozenset({"digitalocean"})


def _certbot_env() -> dict[str, str]:
    """Return subprocess env without OPENSSL_CONF so Certbot outbound ACME/DNS API calls use system defaults."""
    return {k: v for k, v in os.environ.items() if k != "OPENSSL_CONF"}


def build_hardened_ssl_context(cert_path: Path, key_path: Path) -> ssl.SSLContext:
    """Build a strict TLS 1.3-only Post-Quantum SSLContext (ML-KEM hybrid + AEAD; no TLS 1.2, no P-256)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.maximum_version = ssl.TLSVersion.TLSv1_3
    ctx.options |= (
        ssl.OP_NO_COMPRESSION
        | ssl.OP_CIPHER_SERVER_PREFERENCE
        | ssl.OP_SINGLE_ECDH_USE
        | getattr(ssl, "OP_NO_RENEGOTIATION", 0)
    )
    # On OpenSSL 3.5+ with OPENSSL_CONF (/etc/ssl/vrpossible-pqc.cnf), preserve the strict PQC
    # group list (SecP384r1MLKEM1024:X25519MLKEM768, no classical fallback). Only call set_ecdh_curve
    # on older OpenSSL (<3.5) dev hosts where ML-KEM is not compiled in.
    if ssl.OPENSSL_VERSION_INFO < (3, 5, 0) or not os.environ.get("OPENSSL_CONF"):
        ctx.set_ecdh_curve(HARDENED_ECDH_CURVE)
    ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    return ctx


@dataclass
class ActiveCertInfo:
    mode: str
    cert_path: Path
    key_path: Path
    ca_path: Path | None
    subject: str
    issuer: str
    not_after: str
    is_self_signed: bool
    domain: str = ""


def _write_file_atomic(target: Path, data: bytes, mode: int = 0o600) -> None:
    """Atomically write sensitive or config files with owner-only permissions from birth."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        os.chmod(tmp_name, mode)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _sweep_stale_dns_tmp() -> None:
    """Clean up any orphaned manual DNS-01 hook temp directories left behind by a prior crash."""
    tmp_root = Path(tempfile.gettempdir())
    try:
        for entry in tmp_root.glob("vrpossible-dns-*"):
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
    except OSError:
        pass


class TLSManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.certs_dir = settings.certs_dir
        self.local_dir = self.certs_dir / "local"
        self.custom_dir = self.certs_dir / "custom"
        self.le_dir = self.certs_dir / "letsencrypt"
        self.do_ini_path = self.certs_dir / "digitalocean.ini"
        self.webroot_dir = Path("/tmp/vrpossible-acme-webroot")

        self._manual_proc: subprocess.Popen[str] | None = None
        self._manual_signal_file: Path | None = None
        self._manual_challenge_info: dict[str, Any] | None = None
        _sweep_stale_dns_tmp()
        atexit.register(self.cancel_manual_dns01)

    def _ensure_dirs(self) -> None:
        self.local_dir.mkdir(parents=True, exist_ok=True)
        self.custom_dir.mkdir(parents=True, exist_ok=True)
        self.le_dir.mkdir(parents=True, exist_ok=True)

    def _inspect_cert(self, cert_path: Path, key_path: Path, mode: str, ca_path: Path | None = None) -> ActiveCertInfo:
        pem = cert_path.read_bytes()
        cert = x509.load_pem_x509_certificate(pem)
        subject = cert.subject.rfc4514_string()
        issuer = cert.issuer.rfc4514_string()
        try:
            not_after = cert.not_valid_after_utc.isoformat()
        except AttributeError:
            not_after = cert.not_valid_after.isoformat()
        cn_attrs = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        domain = str(cn_attrs[0].value) if cn_attrs else ""
        is_self_signed = mode == "local_ca" or ("VRPossible Local Root CA" in issuer)
        return ActiveCertInfo(
            mode=mode,
            cert_path=cert_path,
            key_path=key_path,
            ca_path=ca_path if (ca_path and ca_path.is_file()) else None,
            subject=subject,
            issuer=issuer,
            not_after=not_after,
            is_self_signed=is_self_signed,
            domain=domain,
        )

    def get_active_cert(self) -> ActiveCertInfo:
        """Select highest-priority available certificate, generating Local CA if none exists."""
        self._ensure_dirs()

        custom_cert = self.custom_dir / "fullchain.pem"
        custom_key = self.custom_dir / "privkey.pem"
        if custom_cert.is_file() and custom_key.is_file():
            return self._inspect_cert(custom_cert, custom_key, mode="custom")

        le_pair = self._find_letsencrypt_cert(self.settings.tls_domain)
        if le_pair is not None:
            le_cert, le_key = le_pair
            mode = "digitalocean" if self.do_ini_path.is_file() else "letsencrypt"
            return self._inspect_cert(le_cert, le_key, mode=mode)

        local_cert, local_key, ca_cert = self.ensure_local_ca_cert()
        return self._inspect_cert(local_cert, local_key, mode="local_ca", ca_path=ca_cert)

    def _find_letsencrypt_cert(self, domain: str = "") -> tuple[Path, Path] | None:
        live_root = self.le_dir / "live"
        if not live_root.is_dir():
            return None
        candidates: list[Path] = []
        if domain:
            candidates.append(live_root / domain)
        for child in sorted(live_root.iterdir()):
            if child.is_dir() and child not in candidates:
                candidates.append(child)
        for folder in candidates:
            cert = folder / "fullchain.pem"
            key = folder / "privkey.pem"
            if cert.is_file() and key.is_file():
                return cert, key
        return None

    def get_status(self, behind_traefik: bool = False) -> dict[str, Any]:
        active = self.get_active_cert()
        return {
            "active_mode": "traefik" if behind_traefik else active.mode,
            "subject": active.subject,
            "issuer": active.issuer,
            "domain": active.domain,
            "not_after": active.not_after,
            "is_self_signed": False if behind_traefik else active.is_self_signed,
            "has_ca_download": active.ca_path is not None and active.ca_path.is_file(),
            "certbot_available": shutil.which("certbot") is not None,
            "behind_traefik": behind_traefik,
            "wizard_required": self.needs_first_run_wizard(behind_traefik=behind_traefik),
            "manual_dns_pending": self._manual_challenge_info is not None,
            "manual_dns_challenge": self._manual_challenge_info,
        }

    def needs_first_run_wizard(self, behind_traefik: bool = False) -> bool:
        if behind_traefik:
            return False
        if self.settings.wizard_completed:
            return False
        active = self.get_active_cert()
        if not active.is_self_signed:
            return False
        return True

    def ensure_local_ca_cert(self, force_regenerate: bool = False) -> tuple[Path, Path, Path]:
        self._ensure_dirs()
        ca_cert_path = self.local_dir / "ca.crt"
        ca_key_path = self.local_dir / "ca.key"
        srv_cert_path = self.local_dir / "server.crt"
        srv_key_path = self.local_dir / "server.key"

        now = datetime.datetime.now(datetime.UTC)

        if force_regenerate or not (ca_cert_path.is_file() and ca_key_path.is_file()):
            ca_key = ec.generate_private_key(ec.SECP384R1())
            ca_name = x509.Name(
                [
                    x509.NameAttribute(NameOID.ORGANIZATION_NAME, "VRPossible"),
                    x509.NameAttribute(NameOID.COMMON_NAME, "VRPossible Local Root CA"),
                ]
            )
            ca_cert = (
                x509.CertificateBuilder()
                .subject_name(ca_name)
                .issuer_name(ca_name)
                .public_key(ca_key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=3650))
                .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                .add_extension(
                    x509.KeyUsage(
                        digital_signature=True,
                        content_commitment=False,
                        key_encipherment=False,
                        data_encipherment=False,
                        key_agreement=False,
                        key_cert_sign=True,
                        crl_sign=True,
                        encipher_only=False,
                        decipher_only=False,
                    ),
                    critical=True,
                )
                .sign(ca_key, hashes.SHA384())
            )
            ca_key_path.write_bytes(
                ca_key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.PKCS8,
                    encryption_algorithm=serialization.NoEncryption(),
                )
            )
            os.chmod(ca_key_path, 0o600)
            ca_cert_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
        else:
            ca_key = serialization.load_pem_private_key(ca_key_path.read_bytes(), password=None)
            ca_cert = x509.load_pem_x509_certificate(ca_cert_path.read_bytes())

        if force_regenerate or not (srv_cert_path.is_file() and srv_key_path.is_file()):
            srv_key = ec.generate_private_key(ec.SECP384R1())
            hostname = socket.gethostname() or "vrpossible"
            cn = self.settings.tls_domain or f"{hostname}.local"

            san_entries: list[x509.GeneralName] = [
                x509.DNSName("localhost"),
                x509.DNSName("vrpossible.local"),
                x509.DNSName(hostname),
                x509.DNSName(f"{hostname}.local"),
                x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
            ]
            if self.settings.tls_domain:
                san_entries.append(x509.DNSName(self.settings.tls_domain))
            for ip_str in get_non_loopback_ipv4s():
                try:
                    san_entries.append(x509.IPAddress(ipaddress.ip_address(ip_str)))
                except ValueError:
                    pass

            srv_name = x509.Name(
                [
                    x509.NameAttribute(NameOID.ORGANIZATION_NAME, "VRPossible"),
                    x509.NameAttribute(NameOID.COMMON_NAME, cn),
                ]
            )
            srv_cert = (
                x509.CertificateBuilder()
                .subject_name(srv_name)
                .issuer_name(ca_cert.subject)
                .public_key(srv_key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=825))
                .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(
                    x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
                    critical=False,
                )
                .sign(ca_key, hashes.SHA384())
            )
            srv_key_path.write_bytes(
                srv_key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.PKCS8,
                    encryption_algorithm=serialization.NoEncryption(),
                )
            )
            os.chmod(srv_key_path, 0o600)
            srv_cert_path.write_bytes(srv_cert.public_bytes(serialization.Encoding.PEM))

        return srv_cert_path, srv_key_path, ca_cert_path

    def ensure_boot_certs(self) -> ActiveCertInfo:
        """Called at startup before Uvicorn binds TLS."""
        self._ensure_dirs()
        if (
            self.settings.tls_domain
            and self.settings.letsencrypt_email
            and self.settings.do_api_token
            and self._find_letsencrypt_cert(self.settings.tls_domain) is None
        ):
            res = self.provision_digitalocean_sync(
                domain=self.settings.tls_domain,
                email=self.settings.letsencrypt_email,
                do_token=self.settings.do_api_token,
                staging=self.settings.letsencrypt_staging,
            )
            if res.get("ok"):
                save_settings(self.settings, {"tls_mode": "digitalocean", "wizard_completed": True})
        elif (
            self.settings.tls_mode == "letsencrypt_http"
            and self.settings.tls_domain
            and self.settings.letsencrypt_email
            and self._find_letsencrypt_cert(self.settings.tls_domain) is None
        ):
            res = self.provision_letsencrypt_http01_sync(
                domain=self.settings.tls_domain,
                email=self.settings.letsencrypt_email,
                staging=self.settings.letsencrypt_staging,
            )
            if res.get("ok"):
                save_settings(self.settings, {"tls_mode": "letsencrypt_http", "wizard_completed": True})

        return self.get_active_cert()

    async def upsert_digitalocean_a_record(self, domain: str, do_token: str, target_ip: str) -> dict[str, Any]:
        parts = domain.strip(".").split(".")
        if len(parts) < 2:
            return {"ok": False, "error": "Invalid domain name for DNS record"}
        root_domain = ".".join(parts[-2:])
        record_name = ".".join(parts[:-2]) or "@"

        headers = {"Authorization": f"Bearer {do_token}", "Content-Type": "application/json"}
        base = f"https://api.digitalocean.com/v2/domains/{root_domain}/records"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(base, headers=headers, params={"type": "A", "name": domain})
            if resp.status_code >= 400:
                return {"ok": False, "error": f"DigitalOcean API error ({resp.status_code}): {resp.text}"}
            records = resp.json().get("domain_records", [])
            payload = {"type": "A", "name": record_name, "data": target_ip, "ttl": 300}
            if records:
                rec_id = records[0]["id"]
                upd = await client.put(f"{base}/{rec_id}", headers=headers, json=payload)
                if upd.status_code >= 400:
                    return {"ok": False, "error": f"Failed updating A record: {upd.text}"}
                return {"ok": True, "action": "updated", "record_id": rec_id, "domain": domain, "ip": target_ip}
            create = await client.post(base, headers=headers, json=payload)
            if create.status_code >= 400:
                return {"ok": False, "error": f"Failed creating A record: {create.text}"}
            return {"ok": True, "action": "created", "domain": domain, "ip": target_ip}

    def provision_digitalocean_sync(
        self,
        domain: str,
        email: str,
        do_token: str,
        propagation_seconds: int = 30,
        staging: bool = False,
        auto_renew: bool = True,
    ) -> dict[str, Any]:
        self._ensure_dirs()
        certbot = shutil.which("certbot")
        if not certbot:
            return {"ok": False, "error": "certbot is not installed in this environment"}

        _write_file_atomic(
            self.do_ini_path,
            f"dns_digitalocean_token = {do_token.strip()}\n".encode("utf-8"),
            mode=0o600,
        )

        cmd = [
            certbot,
            "certonly",
            "--non-interactive",
            "--agree-tos",
            "--key-type",
            "ecdsa",
            "--elliptic-curve",
            "secp384r1",
            "--email",
            email.strip(),
            "--dns-digitalocean",
            "--dns-digitalocean-credentials",
            str(self.do_ini_path),
            "--dns-digitalocean-propagation-seconds",
            str(propagation_seconds),
            "--config-dir",
            str(self.le_dir),
            "--work-dir",
            "/tmp/certbot-work",
            "--logs-dir",
            "/tmp/certbot-logs",
            "-d",
            domain.strip(),
        ]
        if staging:
            cmd.append("--staging")

        try:
            proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=180, env=_certbot_env())
            if proc.returncode != 0:
                return {
                    "ok": False,
                    "error": proc.stderr.strip() or proc.stdout.strip() or "Certbot DigitalOcean provisioning failed",
                }
            save_settings(
                self.settings,
                {
                    "tls_mode": "digitalocean",
                    "tls_domain": domain.strip(),
                    "letsencrypt_email": email.strip(),
                    "do_api_token": do_token.strip(),
                    "letsencrypt_staging": staging,
                    "letsencrypt_auto_renew": auto_renew,
                    "wizard_completed": True,
                },
            )
            return {
                "ok": True,
                "mode": "digitalocean",
                "domain": domain.strip(),
                "restart_required": True,
                "message": f"Let's Encrypt certificate issued via DigitalOcean DNS-01 for {domain.strip()}",
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def provision_letsencrypt_http01_sync(self, domain: str, email: str, staging: bool = False) -> dict[str, Any]:
        self._ensure_dirs()
        certbot = shutil.which("certbot")
        if not certbot:
            return {"ok": False, "error": "certbot is not installed in this environment"}

        self.webroot_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            certbot,
            "certonly",
            "--non-interactive",
            "--agree-tos",
            "--key-type",
            "ecdsa",
            "--elliptic-curve",
            "secp384r1",
            "--email",
            email.strip(),
            "--config-dir",
            str(self.le_dir),
            "--work-dir",
            "/tmp/certbot-work",
            "--logs-dir",
            "/tmp/certbot-logs",
            "-d",
            domain.strip(),
        ]
        if self.settings.http_listener_enabled:
            cmd.extend(["--webroot", "-w", str(self.webroot_dir)])
        else:
            # Bind port 80 ephemerally only for the ACME HTTP-01 challenge; certbot closes it immediately on exit.
            cmd.extend(["--standalone", "--http-01-port", str(self.settings.http_port or 80)])

        if staging:
            cmd.append("--staging")

        try:
            proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=120, env=_certbot_env())
            if proc.returncode != 0:
                return {
                    "ok": False,
                    "error": proc.stderr.strip() or proc.stdout.strip() or "Let's Encrypt HTTP-01 challenge failed",
                }
            save_settings(
                self.settings,
                {
                    "tls_mode": "letsencrypt_http",
                    "tls_domain": domain.strip(),
                    "letsencrypt_email": email.strip(),
                    "letsencrypt_staging": staging,
                    "wizard_completed": True,
                },
            )
            return {
                "ok": True,
                "mode": "letsencrypt_http",
                "domain": domain.strip(),
                "restart_required": True,
                "message": f"Let's Encrypt certificate issued via HTTP-01 for {domain.strip()}",
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def start_manual_dns01(self, domain: str, email: str, staging: bool = False) -> dict[str, Any]:
        self._ensure_dirs()
        self.cancel_manual_dns01()
        certbot = shutil.which("certbot")
        if not certbot:
            return {"ok": False, "error": "certbot is not installed in this environment"}

        work_tmp = Path(tempfile.mkdtemp(prefix="vrpossible-dns01-"))
        token_file = work_tmp / "challenge.json"
        proceed_file = work_tmp / "proceed"
        hook_script = work_tmp / "auth_hook.py"

        hook_script.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, time\n"
            f"with open({str(token_file)!r}, 'w') as f:\n"
            "    json.dump({'domain': os.environ.get('CERTBOT_DOMAIN', ''), "
            "'validation': os.environ.get('CERTBOT_VALIDATION', '')}, f)\n"
            f"deadline = time.time() + 600\n"
            f"while not os.path.exists({str(proceed_file)!r}) and time.time() < deadline:\n"
            "    time.sleep(0.5)\n",
            encoding="utf-8",
        )
        os.chmod(hook_script, 0o700)

        cmd = [
            certbot,
            "certonly",
            "--manual",
            "--preferred-challenges",
            "dns",
            "--manual-auth-hook",
            str(hook_script),
            "--non-interactive",
            "--agree-tos",
            "--key-type",
            "ecdsa",
            "--elliptic-curve",
            "secp384r1",
            "--email",
            email.strip(),
            "--config-dir",
            str(self.le_dir),
            "--work-dir",
            "/tmp/certbot-work",
            "--logs-dir",
            "/tmp/certbot-logs",
            "-d",
            domain.strip(),
        ]
        if staging:
            cmd.append("--staging")

        self._manual_signal_file = proceed_file
        self._manual_proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_certbot_env()
        )

        for _ in range(50):
            if token_file.is_file():
                import json

                data = json.loads(token_file.read_text(encoding="utf-8"))
                self._manual_challenge_info = {
                    "domain": domain.strip(),
                    "email": email.strip(),
                    "staging": staging,
                    "record_name": f"_acme-challenge.{data.get('domain', domain.strip())}",
                    "record_type": "TXT",
                    "record_value": data.get("validation", ""),
                }
                return {"ok": True, "challenge": self._manual_challenge_info}
            if self._manual_proc.poll() is not None:
                out, err = self._manual_proc.communicate()
                self.cancel_manual_dns01()
                return {"ok": False, "error": err.strip() or out.strip() or "Certbot exited unexpectedly"}
            await asyncio.sleep(0.5)

        self.cancel_manual_dns01()
        return {"ok": False, "error": "Timed out waiting for Let's Encrypt DNS-01 challenge token"}

    async def complete_manual_dns01(self) -> dict[str, Any]:
        if not self._manual_proc or not self._manual_signal_file or not self._manual_challenge_info:
            return {"ok": False, "error": "No pending manual DNS-01 challenge"}

        info = dict(self._manual_challenge_info)
        self._manual_signal_file.write_text("go", encoding="utf-8")

        def _wait() -> tuple[int, str, str]:
            assert self._manual_proc is not None
            out, err = self._manual_proc.communicate(timeout=90)
            return self._manual_proc.returncode, out, err

        try:
            code, out, err = await asyncio.to_thread(_wait)
        except Exception as exc:
            self.cancel_manual_dns01()
            return {"ok": False, "error": str(exc)}

        self.cancel_manual_dns01()
        if code != 0:
            return {"ok": False, "error": err.strip() or out.strip() or "DNS-01 TXT verification failed"}

        save_settings(
            self.settings,
            {
                "tls_mode": "letsencrypt_dns",
                "tls_domain": info["domain"],
                "letsencrypt_email": info["email"],
                "letsencrypt_staging": info.get("staging", False),
                "wizard_completed": True,
            },
        )
        return {
            "ok": True,
            "mode": "letsencrypt_dns",
            "domain": info["domain"],
            "restart_required": True,
            "message": f"Let's Encrypt certificate issued via Manual DNS-01 for {info['domain']}",
        }

    def cancel_manual_dns01(self) -> None:
        if self._manual_proc and self._manual_proc.poll() is None:
            try:
                self._manual_proc.terminate()
                self._manual_proc.wait(timeout=5)
            except Exception:
                try:
                    self._manual_proc.kill()
                except Exception:
                    pass
        self._manual_proc = None
        self._manual_signal_file = None
        self._manual_challenge_info = None

    def save_custom_cert(self, cert_pem: str, key_pem: str) -> dict[str, Any]:
        self._ensure_dirs()
        try:
            cert_bytes = cert_pem.strip().encode("utf-8")
            key_bytes = key_pem.strip().encode("utf-8")
            cert = x509.load_pem_x509_certificate(cert_bytes)
            key = serialization.load_pem_private_key(key_bytes, password=None)
            if cert.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            ) != key.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            ):
                return {"ok": False, "error": "Certificate and private key do not match"}
        except Exception as exc:
            return {"ok": False, "error": f"Invalid PEM certificate or key: {exc}"}

        cert_path = self.custom_dir / "fullchain.pem"
        key_path = self.custom_dir / "privkey.pem"
        _write_file_atomic(cert_path, cert_bytes + b"\n", mode=0o644)
        _write_file_atomic(key_path, key_bytes + b"\n", mode=0o600)

        save_settings(self.settings, {"tls_mode": "custom", "wizard_completed": True})
        return {"ok": True, "mode": "custom", "restart_required": True}

    def renew_if_applicable_sync(self) -> dict[str, Any]:
        """Auto-renew Let's Encrypt certs ONLY when auto-renew is enabled and an auto-renewable mode is active."""
        if not self.settings.letsencrypt_auto_renew:
            return {"skipped": True, "reason": "Auto-renew is disabled"}
        if self.settings.tls_mode not in (API_KEY_DNS_PROVIDERS | {"letsencrypt_http"}):
            return {"skipped": True, "reason": "Not using auto-renewable Let's Encrypt mode"}
        certbot = shutil.which("certbot")
        if not certbot or not (self.le_dir / "live").is_dir():
            return {"skipped": True, "reason": "No certbot live certificates present"}

        cmd = [
            certbot,
            "renew",
            "--non-interactive",
            "--config-dir",
            str(self.le_dir),
            "--work-dir",
            "/tmp/certbot-work",
            "--logs-dir",
            "/tmp/certbot-logs",
        ]
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=180, env=_certbot_env())
        return {"ok": proc.returncode == 0, "stdout": proc.stdout, "stderr": proc.stderr}
