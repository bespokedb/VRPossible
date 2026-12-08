<p align="center">
  <img src="https://raw.githubusercontent.com/bespokedb/VRPossible/main/assets/icon.png" alt="VRPossible Logo" width="96" />
</p>

# 🔒 VRPossible Security Policy

<p align="center">
  <img src="https://img.shields.io/badge/TLS-SSL_Labs_A+-ffae00?style=flat&logo=letsencrypt&logoColor=black" alt="TLS SSL Labs A+" />
  <img src="https://img.shields.io/badge/HSTS-Preload_2_Years-2EA44F?style=flat&logo=cloudflare&logoColor=white" alt="HSTS Preload" />
  <img src="https://img.shields.io/badge/CSP-Strict_script--src_self-007EC6?style=flat&logo=mozilla&logoColor=white" alt="Strict CSP" />
  <img src="https://img.shields.io/badge/Port_80-100%25_Off_Default-111111?style=flat&logo=docker&logoColor=white" alt="Port 80 Off by Default" />
  <img src="https://img.shields.io/badge/Supply_Chain-Zero_npm_+_SHA--256-2EA44F?style=flat&logo=dependabot&logoColor=white" alt="Zero npm and SHA-256 Verified" />
  <a href="README.md"><img src="https://img.shields.io/badge/Back_to-README-555555?style=flat&logo=github&logoColor=white" alt="Back to README" /></a>
</p>

## ✅ Supported Versions

Security updates are provided for the latest release and the `main` branch published to `ghcr.io/bespokedb/vrpossible:latest` (`linux/amd64` and `linux/arm64`).

| Version | Supported |
| :--- | :--- |
| `latest` / `main` | ✅ Yes |
| Older tags | ❌ No |

---

## 🛡️ Security Architecture & Hardening

### Transport & Network Hardening
- **Strict Post-Quantum TLS 1.3 Only (ML-KEM, No Classical Fallback)**: Powered by OpenSSL 3.5 (`docker/vrpossible-pqc.cnf`), the hardened `SSLContext` enforces TLS 1.3 exclusively (`minimum_version = maximum_version = TLSv1_3`; TLS 1.2 and older disabled) with Post-Quantum hybrid key exchange **preferring `SecP384r1MLKEM1024` (NIST Level 5 ML-KEM-1024 + P-384) and negotiating `X25519MLKEM768` (ML-KEM-768 + X25519)** with **zero classical fallback** (no plain `secp384r1`, no `P-256`, no plain `X25519`), AEAD ciphers only (`TLS_AES_256_GCM_SHA384`, `TLS_CHACHA20_POLY1305_SHA256`), `OP_NO_COMPRESSION`, `OP_CIPHER_SERVER_PREFERENCE`, `OP_SINGLE_ECDH_USE`, and `OP_NO_RENEGOTIATION`. Both Local Root CA and Let's Encrypt provisioning generate ECDSA P-384 (`secp384r1`, SHA-384) private keys and CSRs, and the OpenSSL 3.5 runtime is ready for Let's Encrypt ML-DSA / Merkle Tree Certificates when available.
- **Port 80 100% Off by Default**: Internal HTTP port `80` is not bound at all (not even for redirects) unless `TRAEFIK_ENABLED=true` or `TLS_MODE=traefik` is explicitly configured. Let's Encrypt HTTP-01 binds port `80` ephemerally via `certbot --standalone` only for the seconds of the ACME handshake and closes it immediately upon completion.
- **HSTS Preload**: Every HTTPS and Traefik-terminated HTTPS response emits `Strict-Transport-Security: max-age=63072000; includeSubDomains; preload`.

### Browser & HTTP Header Hardening
- **Strict URL-Agnostic CSP**: Serves `Content-Security-Policy` with `default-src 'self'; script-src 'self'` (zero `'unsafe-inline'` scripts, zero `'unsafe-eval'`), `media-src 'self' blob:`, `font-src 'self' data:`, `object-src 'none'`, `base-uri 'self'`, `form-action 'self'`, `frame-ancestors 'self'`, and `upgrade-insecure-requests`.
- **Additional Security Headers**: `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options: SAMEORIGIN`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, and `Cache-Control: no-store` on all sensitive authentication, wizard, settings, and favorites API responses.
- **DOM XSS & Input Validation**: Frontend DOM rendering constructs elements programmatically via `.textContent` (avoiding untrusted `.innerHTML` interpolation). Backend media-server proxy routes validate upstream `item_id` and `media_source_id` segments strictly (`^[A-Za-z0-9_.-]{1,128}$`) and enforce `http://`/`https://` URL scheme validation on `MEDIA_SERVER_URL` to prevent path injection and SSRF.
- **RFC 9116 `/.well-known/security.txt`**: Built-in disclosure endpoint at `GET /.well-known/security.txt` alongside self-hosted `/security`, `/privacy`, `/terms`, `/cookie`, `/retention`, and `/accessibility` pages.

### Authentication & Access Control
- **3-Mode Zero-Dependency Auth**: Optional per-user **Emby/Jellyfin pass-through auth** (scopes every API/stream call to that user's own `AccessToken` and library permissions, with optional Guest Mode for local `/media`), **Local SQLite User DB** (`/config/vrpossible.db`, mode `0600`), or **PIN-based login**.
- **Salted `scrypt` & `HttpOnly` Cookies**: Passwords and PINs are hashed with stdlib `hashlib.scrypt` + per-record 16-byte random salts and constant-time comparison (`hmac.compare_digest`). Sessions are stored server-side behind `HttpOnly; Secure; SameSite=Strict` cookies protecting both API routes and raw `/api/library/*/stream` media URLs.
- **Brute-Force Protection**: Per-IP sliding-window rate limiter enforces a 60-second lockout (`HTTP 429` + `Retry-After`) after 5 failed login attempts.
- **Safe Admin Recovery**: Lockout recovery requires manually adding `RESET_AUTH=true` (intentionally omitted from all default templates) and displays an in-app red warning banner until removed.

### Supply Chain & Container Isolation
- **Zero `npm` / SHA-256 Verified Assets**: No Node.js or `npm` packages exist in the image. All 4 vendored frontend files (`three.min.js`, `video.min.js`, `video-js.min.css`, `videojs-fantasy.css`) are verified with `sha256sum -c` during the Docker build, with zero runtime CDN calls. Full inventory in [SUBPROCESSORS.md](SUBPROCESSORS.md).
- **Non-Root Runtime & Secret Isolation**: Drops privileges to `PUID:PGID` via `gosu` (only `cap_net_bind_service=+ep` on `python3`). API keys and tokens are stored mode `0600` in `/config/settings.json` and redacted from all public API responses.
- **Read-Only Media & Safe XML**: `/media` is mounted read-only (`ro`) with strict path-traversal containment, and `.nfo` sidecar XML files are parsed exclusively via `defusedxml`.

---

## 📣 Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, report vulnerabilities privately via:
- **GitHub Security Advisories**: https://github.com/bespokedb/VRPossible/security/advisories/new
- **Email (RFC 9116)**: `security@bespokedb.cloud`

Please include:
1. A clear description of the vulnerability and its potential impact.
2. Steps to reproduce or a minimal proof-of-concept.
3. Affected container tag / commit SHA and deployment environment (e.g., Unraid, TrueNAS SCALE, ZimaOS, Traefik).

We aim to acknowledge reports within **72 hours** and publish a patched multi-arch image promptly.
