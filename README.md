<p align="center">
  <img src="https://raw.githubusercontent.com/bespokedb/VRPossible/main/assets/icon.png" alt="VRPossible Logo" width="128" />
</p>

# 🥽 VRPossible

<p align="center">
  <img src="https://img.shields.io/badge/Emby-Supported-52B54B?style=flat&logo=emby&logoColor=white" alt="Emby Supported" />
  <img src="https://img.shields.io/badge/Jellyfin-Supported-00A4DC?style=flat&logo=jellyfin&logoColor=white" alt="Jellyfin Supported" />
  <img src="https://img.shields.io/badge/Unraid-Ready-F15A2C?style=flat&logo=unraid&logoColor=white" alt="Unraid Ready" />
  <img src="https://img.shields.io/badge/TrueNAS_SCALE-Ready-0095D5?style=flat&logo=truenas&logoColor=white" alt="TrueNAS SCALE Ready" />
  <img src="https://img.shields.io/badge/ZimaOS-Ready-111111?style=flat&logo=docker&logoColor=white" alt="ZimaOS Ready" />
  <a href="https://github.com/bespokedb/VRPossible/actions/workflows/docker-publish.yml"><img src="https://img.shields.io/github/actions/workflow/status/bespokedb/VRPossible/docker-publish.yml?style=flat&label=GHCR%20Build" alt="GHCR Build Status" /></a>
  <a href="DOCKER_CONFIG.md"><img src="https://img.shields.io/badge/Docker_Config-Reference-2496ED?style=flat&logo=docker&logoColor=white" alt="Docker Config Reference" /></a>
  <a href="SUBPROCESSORS.md"><img src="https://img.shields.io/badge/Sub--Processors-Zero_npm-2EA44F?style=flat&logo=dependabot&logoColor=white" alt="Sub-Processors & Packages" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-ffae00?style=flat" alt="MIT License" /></a>
</p>

**VRPossible** is a self-hosted, hardware-universal browser VR video player packaged as a multi-arch (`linux/amd64` and `linux/arm64`) Docker image (`ghcr.io/bespokedb/vrpossible:latest`) for **Unraid**, **TrueNAS SCALE**, **ZimaOS / CasaOS**, and standard Docker hosts, with an installable PWA and a downloadable offline `file://` standalone HTML player.

Designed for **smooth, high-framerate 2D flat-screen viewing of 6K-8K VR video** directly in modern desktop and mobile browsers with zero server transcoding, zero external CDN calls, native **Emby** and **Jellyfin** integration, direct local `/media` NAS mount playback, and full `.nfo`, `.bif` hover-scrubbing, and `.srt`/`.vtt` subtitle support.

---

## ✨ Key Features & Benefits

- **🖥️ Non-VR Desktop Viewing First**: Watch 180° and 360° stereoscopic VR videos smoothly on any modern monitor with mouse drag, scroll-wheel zoom, `W/A/S/D` panning, Gamepad sticks, Theater Mode (`H`), single-eye Left/Right toggle (`X`), customizable drag-and-drop toolbar controls, and one-click recenter - without needing a headset.
- **⚡ Hardware-Tuned WebGL2 Engine**: Eliminates 8K browser slowdowns by automatically selecting between Single-Eye 2D Canvas Blit (for Apple Silicon & on-die iGPUs) and Direct GPU `VideoTexture` (for discrete GPUs).
- **🎬 Native Emby & Jellyfin Support + Local SQLite Favorites**: Connect either media server via a single generic `MEDIA_SERVER` variable to browse libraries, filter by Continue Watching / Recently Added / genres / studios, sync resume points, stream directly, and bookmark favorites privately in VRPossible's own server-side SQLite database (`/config/vrpossible.db`).
- **📂 Direct NAS Mount Streaming (`206 Partial Content`)**: Point `/media` at any Unraid share under `/mnt/user/` for zero-proxy, instant-seek byte-range playback directly off disk.
- **🎞️ Jellyfin Trickplay, `.bif` Hover Scrubbing, `.nfo` Metadata & `.srt`/`.vtt` Subtitles**: Native Jellyfin Trickplay sprite-sheet scrubbing (primary when Jellyfin is the active server, no `.bif` fallback), Emby `.bif` indexes, local `/media` `.bif` + `.trickplay` folder detection (`.bif` wins when both exist), `.nfo` XML parsing, and auto-discovered or drag-and-drop `.srt`/`.vtt` subtitles (`C`).
- **🕶️ Incognito Mode & Flexible Authentication**: One-click Incognito toggle suppresses Emby/Jellyfin watch-history reporting, and an optional 3-mode Auth Wizard supports per-user Emby/Jellyfin pass-through login (with optional Guest Mode for local `/media`), a Local SQLite user database, or PIN-based login with Remember Me and per-IP rate limiting.
- **📦 Installable PWA & Standalone Offline HTML (`file://`)**: Install as a desktop/mobile PWA (`/sw.js`) or download a self-contained `VRPossible-Standalone.html` (`GET /api/system/standalone/download`) to double-click locally with no server required.
- **🔒 Post-Quantum Hardened HTTPS (TLS 1.3 Only, ML-KEM) & Zero-CDN Supply Chain**: All 4 vendored frontend assets (`Three.js`, `Video.js`, themes) are SHA-256 verified at build time with zero `npm` packages. Enforces TLS 1.3 exclusively with Post-Quantum hybrid key exchange (**prefers `SecP384r1MLKEM1024`, negotiates `X25519MLKEM768`, no classical fallback, no TLS 1.2, no P-256**), ECDSA P-384 certificates (ready for Let's Encrypt ML-DSA), AEAD ciphers (`TLS_AES_256_GCM_SHA384`), live zero-downtime certificate hot-reload, HSTS headers, strict `script-src 'self'` CSP, port 80 disabled by default, WCAG 2.1 AA accessibility, dedicated legal/compliance pages, and RFC 9116 `/.well-known/security.txt`.

> [!NOTE]
> **Post-Quantum Browser Compatibility:** Because VRPossible enforces **strict TLS 1.3 Post-Quantum ML-KEM key exchange with zero classical fallback** (`SecP384r1MLKEM1024:X25519MLKEM768`), a modern browser with ML-KEM support is required: **Chrome / Edge / Brave 131+**, **Firefox 132+**, or **Safari on macOS Tahoe (26) / iOS & iPadOS 26+**. Older browsers or legacy TLS clients without ML-KEM support will be rejected by design.

---

## 🚀 Hardware Profiles

VRPossible replaces single-device assumptions with a persistent **Hardware Profile** dropdown plus a full **Custom...** tuning modal:

| Profile | Best For | Pipeline & Defaults |
| :--- | :--- | :--- |
| **Auto-Detect** | Any modern browser | Inspects WebGL2 GPU string & selects optimal tier automatically |
| **Apple Silicon (M5 / M6)** | M5 & M6 Macs | Single-Eye Blit @ `2880px` (3K), `1.75x` DPR, Metal `64×64` compositor lock |
| **Apple Silicon (M1 - M4)** | M1, M2, M3, M4 Macs | Single-Eye Blit @ `2048px` (2K), `1.5x` DPR, Metal `64×64` compositor lock |
| **Dedicated GPU (RTX / Radeon / Arc A·B·C)** | NVIDIA RTX, AMD Radeon, Intel Arc A/B/C | Direct GPU `VideoTexture` (unscaled), `2.0x` DPR, `96×64` mesh, AA on |
| **Post-Arc On-Die iGPU** | Intel 12th Gen+ / Core Ultra / AMD RDNA | Single-Eye Blit @ `2048px`, `1.5x` DPR, `64×48` mesh |
| **Pre-Arc On-Die iGPU** | Intel ≤11th Gen / AMD Vega | Single-Eye Blit @ `1440px`, `1.0x` DPR, `48×32` mesh |
| **VR Headset Browser** | Quest 3 / Vision Pro | Direct `VideoTexture`, `2880px`, docked 3-panel browser layout & immersive WebXR theater HUD |
| **Mobile / Tablet** | Modern iOS / Android | Single-Eye Blit @ `1440px`, `1.0x` DPR, 30 fps render cap |
| **Maxed Out (Unthrottled / Raw)** | Workstation GPUs / benchmarking | Direct GPU `VideoTexture` (unscaled raw), `3.0x` DPR, `128×96` mesh, AA on |
| **Custom...** | Power users | Tune upload mode, eye resolution, DPR, mesh segments, FOV, sensitivity & AA |

---

## 🌐 Supported VR Projections & Playback Tools

- **Equirectangular**: `180° SBS`, `180° TB`, `180° Mono`, `360° SBS`, `360° TB`, `360° Mono`
- **Equidistant Fisheye**: `180° Fisheye (SBS)`, `190° Fisheye (SBS)`, `200° Fisheye (MKX200 / Canon RF5.2)`
- **Flat 2D**: `Flat 2D (1 Eye Crop)` and `Flat 2D (Raw)`
- **Stereoscopic WebXR Headset Mode (Meta Quest 3 / Vision)**: Enabled on `VR Headset Browser` and `Maxed Out` profiles (or via Custom Profile). Includes a docked 3-panel browser layout while browsing and a floating 3D theater HUD inside VR with movie title, actors, Emby/Jellyfin item or collection logo, addressable BIF hover-scrubbing, volume slider, favorite star, `0.25x–1.75x` thumbstick zoom, `±10s` thumbstick skip, and long-trigger camera angle rotation.
- **Direct Play Only + HEVC Check**: Uses `MediaCapabilities` pre-flight detection to warn if a browser/OS lacks native HEVC hardware decoding (with a *"Don't show this again"* checkbox).
- **Keyboard & Gamepad Controls**: `L` Library Drawer • `Space` Play/Pause • `←`/`→` Skip 10s (`Ctrl/Cmd` 30s) • `↑`/`↓` Volume • `W/A/S/D` Pan • `Wheel` Zoom • `R` Recenter • `X` Eye Left/Right • `C` Subtitles • `H` Theater Mode • `U` Unload Video • `F` Fullscreen • `M` Mute • `O` Open Local File • Gamepad sticks/triggers/buttons supported.

---

## 🐳 Multi-Platform NAS Deployment

One universal multi-arch OCI image (`ghcr.io/bespokedb/vrpossible:latest` - `linux/amd64` + `linux/arm64`) runs identically across **Unraid**, **TrueNAS SCALE**, and **ZimaOS / CasaOS**:

| Platform | Template | Default `PUID:PGID` | `PLATFORM` |
| :--- | :--- | :--- | :--- |
| **Unraid** | [`deploy/unraid/vrpossible.xml`](deploy/unraid/vrpossible.xml) | `99:100` | `unraid` |
| **TrueNAS SCALE** | [`deploy/truenas/docker-compose.yml`](deploy/truenas/docker-compose.yml) | `568:568` | `truenas` |
| **ZimaOS / CasaOS** | [`deploy/zimaos/docker-compose.yml`](deploy/zimaos/docker-compose.yml) | `1000:1000` | `zimaos` |

For the full single-table reference of all ports, volumes, environment variables, Traefik labels, and platform quick-start steps, see **[DOCKER_CONFIG.md](DOCKER_CONFIG.md)**.

---

## 🔒 Documentation, Security & Licensing

- **Docker Configuration**: See [DOCKER_CONFIG.md](DOCKER_CONFIG.md) for the complete container configuration table (ports, volumes, env vars, Traefik labels) and NAS quick-start guides.
- **Documentation & OpenAPI**: Full deployment, configuration, player, and API reference docs live in [`docs/`](docs/index.md) (pre-configured for **Read the Docs** via `.readthedocs.yaml` + `mkdocs.yml`), paired with a machine-readable OpenAPI 3.1 spec in **[swagger.yaml](swagger.yaml)**.
- **Sub-Processors & Packages**: See [SUBPROCESSORS.md](SUBPROCESSORS.md) for the complete inventory of SHA-256 verified vendored assets, Python/OS packages, and optional external services (zero `npm` packages).
- **Security Policy**: See [SECURITY.md](SECURITY.md) for our security architecture and how to report vulnerabilities privately.
- **License**: Released under the [MIT License](LICENSE).
