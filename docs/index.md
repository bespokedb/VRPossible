# VRPossible

VRPossible is a self-hosted browser VR video player packaged as a multi-arch (`linux/amd64`, `linux/arm64`) OCI image (`ghcr.io/bespokedb/vrpossible:latest`). It is built for direct-play flat-screen viewing of 6K-8K 180° and 360° VR video on modern hardware, with optional opt-in WebXR headset support, an installable PWA, and a downloadable offline `file://` standalone HTML player.

## Architecture

```text
Browser (Desktop / Mobile / PWA)
  └── HTTPS :443 (or Traefik -> HTTP :80)
        └── FastAPI + Uvicorn (app/main.py)
              ├── Static UI (vendored Three.js + Video.js, zero external CDNs)
              ├── Auth & SQLite Store (app/services/auth_manager.py -> /config/vrpossible.db)
              ├── Media Server Client (app/services/media_server.py -> Emby or Jellyfin)
              ├── Local /media Browser & HTTP 206 Range Streamer (app/routers/library.py)
              ├── .nfo XML, .srt/.vtt Subtitles & .bif Binary Parsers (app/services/)
              ├── Offline Standalone HTML Builder (app/services/standalone_builder.py)
              └── TLS Manager (app/tls_manager.py -> DigitalOcean DNS-01, Let's Encrypt, Local CA)
```

## Source Layout

| Path | Responsibility |
| :--- | :--- |
| `app/main.py` | FastAPI factory, HTTPS/HTTP listeners, auth & security-header middleware |
| `app/config.py` | Environment variable + `/config/settings.json` loader and secret redaction |
| `app/network.py` | Interface IP discovery for TLS SANs, URL validation, and media server reachability probes |
| `app/tls_manager.py` | Certbot (DigitalOcean DNS-01, HTTP-01, manual DNS-01), custom PEM, and local Root CA |
| `app/services/auth_manager.py` | 3-mode auth, salted `scrypt` hashes, session cookies, per-IP rate limiting, SQLite Favorites |
| `app/services/media_server.py` | Emby and Jellyfin REST client, local `/media` path mapping, chapter images, playback reporting |
| `app/services/nfo_parser.py` | `defusedxml` `.nfo` metadata parser, `.srt` -> WebVTT converter, and projection auto-detector |
| `app/services/bif_reader.py` | Binary `.bif` index reader for scrub thumbnails and auto screencaps |
| `app/services/standalone_builder.py` | Single-file offline `file://` HTML player generator |
| `app/routers/` | HTTP routes for `/api/auth`, `/api/system`, `/api/library`, `/api/wizard`, and legal pages |
| `app/static/` | Vanilla ES-module frontend (`index.html`, `manifest.json`, `sw.js`, `css/app.css`, `js/*.js`) |
