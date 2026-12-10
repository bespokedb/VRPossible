<p align="center">
  <img src="https://raw.githubusercontent.com/bespokedb/VRPossible/main/assets/icon.png" alt="VRPossible Logo" width="96" />
</p>

# 📦 VRPossible Sub-Processors & Package Inventory

<p align="center">
  <img src="https://img.shields.io/badge/Node.js_%2F_npm-0_Packages-2EA44F?style=flat&logo=npm&logoColor=white" alt="Zero npm Packages" />
  <img src="https://img.shields.io/badge/SHA--256-Verified_Assets-007EC6?style=flat&logo=dependabot&logoColor=white" alt="SHA-256 Verified Assets" />
  <img src="https://img.shields.io/badge/Runtime_CDN-Zero_Calls-111111?style=flat&logo=cloudflare&logoColor=white" alt="Zero Runtime CDN Calls" />
  <img src="https://img.shields.io/badge/Python-3.12--slim-3776AB?style=flat&logo=python&logoColor=white" alt="Python 3.12-slim" />
  <img src="https://img.shields.io/badge/TLS-SSL_Labs_A+-ffae00?style=flat&logo=letsencrypt&logoColor=black" alt="TLS SSL Labs A+" />
  <a href="README.md"><img src="https://img.shields.io/badge/Back_to-README-555555?style=flat&logo=github&logoColor=white" alt="Back to README" /></a>
</p>

VRPossible is designed with a **minimal, auditable supply chain**:

- **Zero Node.js / Zero `npm`**: There is no `package.json`, no `node_modules`, and no JS build toolchain anywhere in the Docker image.
- **SHA-256 Verified Vendored Assets**: All 4 static frontend files are downloaded at Docker build time and verified with `sha256sum -c` before being baked into `/app/app/static/vendor/`. The runtime container makes **zero** external CDN calls.
- **Zero Telemetry / Zero Mandatory Sub-Processors**: VRPossible runs 100% offline by default. External endpoints are contacted **only** if you explicitly configure Let's Encrypt, DigitalOcean DNS-01, or your own Emby/Jellyfin server.

---

## 🌐 Vendored Frontend Assets (Build-Time Only, SHA-256 Verified)

Every file below is fetched during the Docker `builder` stage in [`Dockerfile`](Dockerfile), verified against its pinned SHA-256 digest (`sha256sum -c`), and served locally from `/static/vendor/`.

| Asset | Package / Version | License | Build-Time Source | SHA-256 Digest |
| :--- | :--- | :--- | :--- | :--- |
| `three.min.js` | **Three.js** `r128` | MIT | `cdnjs.cloudflare.com` | `9274bbcec8d96168626c732b5d31c775aa8cfb7eaa0599bec0c175908a2c1ce2` |
| `video.min.js` | **Video.js** `7.21.1` | Apache-2.0 | `vjs.zencdn.net` | `78ec90aeeb78b54c0c38b2011a7908947143b4c5f70123f48f252dca2510c25e` |
| `video-js.min.css` | **Video.js CSS** `7.21.1` | Apache-2.0 | `vjs.zencdn.net` | `a600e503fc0dcb171bd2ce6b639bbb5cf35b91ccc3c045324a7a4e2603683a0f` |
| `videojs-fantasy.css` | **@videojs/themes** `1.0.1` *(CSS only)* | Apache-2.0 | `unpkg.com` | `31e16f315704f3bcc9a44356c18082654a402d9a3cdb13443949b0ebda2d1698` |

---

## 🐍 Python Runtime Packages

Installed into an isolated `/opt/venv` on `python:3.12-slim` from [`requirements.txt`](requirements.txt) and [`Dockerfile`](Dockerfile):

| Package | Version Constraint | License | Purpose |
| :--- | :--- | :--- | :--- |
| `fastapi` | `>=0.115.0,<1.0` | MIT | REST API, static file serving, HTTP middleware & HSTS headers |
| `uvicorn[standard]` | `>=0.34.0,<1.0` | BSD-3-Clause | ASGI HTTPS server with Post-Quantum TLS 1.3-only `SSLContext` |
| `httpx` | `>=0.28.0,<1.0` | BSD-3-Clause | Async HTTP client for Emby/Jellyfin and optional DigitalOcean API |
| `aiofiles` | `>=24.1.0,<25.0` | Apache-2.0 | Async file I/O for local media streaming |
| `cryptography` | `>=43.0.0` | Apache-2.0 / BSD | Local Root CA generation, SAN leaf signing, and custom PEM validation |
| `defusedxml` | `>=0.7.1` | PSF-2.0 | XXE-safe `.nfo` XML metadata parsing |
| `pydantic` | `>=2.10.0,<3.0` | MIT | Strict request/response schema validation |
| `certbot` | latest PyPI at build | Apache-2.0 | Optional Let's Encrypt ACME client (never runs unless LE is configured) |
| `certbot-dns-digitalocean` | latest PyPI at build | Apache-2.0 | Optional DigitalOcean DNS-01 ACME authenticator plugin |

---

## 🐧 Runtime OS Packages (`python:3.12-slim`)

Only four minimal Debian packages are installed in the final runtime image:

| Package | Purpose |
| :--- | :--- |
| `ca-certificates` | Trusted root CA bundle for outbound HTTPS (Let's Encrypt / DigitalOcean / Emby HTTPS) |
| `gosu` | Drops root privileges to `PUID:PGID` inside `docker/entrypoint.sh` |
| `iproute2` | Local container interface IP discovery (`ip -j addr show`) for TLS SANs & diagnostics |
| `libcap2-bin` | Applies `cap_net_bind_service=+ep` to `python3` so non-root can bind port `443` (and ephemeral `80` during HTTP-01) |

> **Build-Stage Only (Excluded from Runtime Image)**: `build-essential`, `curl`, `libffi-dev`, and `libssl-dev` exist only in the `builder` stage and are discarded before producing the final OCI image.

---

## 🌍 Optional External Sub-Processors (Disabled by Default)

VRPossible makes **zero outbound internet connections** in default/offline mode (Local Root CA, Custom PEM, or Traefik). External services are contacted **only** when explicitly configured by the administrator:

| Service | When Contacted | Data Sent |
| :--- | :--- | :--- |
| **Let's Encrypt (ISRG)** | Only if you select Let's Encrypt (DigitalOcean DNS-01, Manual DNS-01, or HTTP-01) | Domain name, ACME registration email, public key CSR |
| **DigitalOcean API** | Only if you provide `DO_API_TOKEN` for DNS-01 or A-record upsert | Bearer token, DNS TXT/A record updates for your configured domain |
| **Self-Hosted Emby / Jellyfin** | Only if you configure `MEDIA_SERVER_URL` & `MEDIA_SERVER_KEY` | Stays on your own LAN/VPN; never leaves your infrastructure |
