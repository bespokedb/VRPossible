# API & Code Reference

A full machine-readable **OpenAPI 3.1** specification is maintained at [`swagger.yaml`](https://github.com/bespokedb/VRPossible/blob/main/swagger.yaml) (compatible with Swagger UI, Redoc, Postman, and Insomnia). Runtime `/docs` and `/redoc` are intentionally disabled inside the production container to minimize attack surface.

## HTTP Endpoints

### System (`/api/system`)
- `GET /api/system/health` - Liveness probe (always exempt from authentication and HTTPS-only checks)
- `GET /api/system/status` - Redacted settings, network diagnostics, TLS state, and media mount status
- `GET /api/system/network` - Active interfaces and Traefik/port status
- `POST /api/system/network/test` - Reachability and API-key check against `MEDIA_SERVER_URL` (supports unsaved form overrides)
- `GET /api/system/standalone/download` - Download a single-file, offline `file://`-native `VRPossible-Standalone.html`
- `POST /api/system/settings` - Persist runtime settings to `/config/settings.json`
- `GET /sw.js` - Root-scoped PWA service worker

### Library, Subtitles, Favorites & Streaming (`/api/library`)
- `GET /api/library/local/browse?path=&search=` - Browse `/media` folders with `.nfo`, `.bif`, and subtitle enrichment
- `GET /api/library/local/stream/{token}` - Async HTTP `206 Partial Content` byte-range file stream
- `GET /api/library/local/poster/{token}` - Local artwork file
- `GET /api/library/local/subtitle/{token}` - Local `.vtt`/`.srt` subtitle track (auto-converts `.srt` to WebVTT)
- `GET /api/library/local/bif/{token}/meta|poster|frame/{index}` - Binary `.bif` metadata and JPEG frames (takes priority over `.trickplay` on `/media`)
- `GET /api/library/local/trickplay/{token}/meta|tile/{tile_index}` - Local `.trickplay` sprite-sheet folder metadata and JPEG tiles (used on `/media` when no `.bif` is present)
- `GET /api/library/server/libraries` - List Emby/Jellyfin media libraries
- `GET /api/library/server/items` - Paginated item search with `view` (`all`, `continue`, `recent`), `sort_by`/`sort_order`, library, genre, studio, and person filters
- `GET /api/library/server/filters` - Genre and studio dropdown lists (`/Genres`, `/Studios`, `/Items/Filters2`)
- `GET /api/library/server/image/{item_id}` - Primary poster proxy
- `GET /api/library/server/chapter-image/{item_id}/{chapter_index}` - Chapter screencap proxy
- `GET /api/library/server/trickplay/{item_id}/{width}/{tile_index}` - Jellyfin Trickplay sprite-sheet tile proxy (primary scrubber when Jellyfin is the active server, with no `.bif` fallback)
- `GET /api/library/server/bif/{item_id}/meta|frame/{index}` - Remote Emby `.bif` trickplay metadata and JPEG frames
- `GET /api/library/server/stream/{item_id}` - Direct static byte-range proxy stream
- `GET /api/library/server/subtitle/{item_id}/{media_source_id}/{stream_index}` - WebVTT subtitle proxy from Emby/Jellyfin
- `POST /api/library/server/playback` - Start/progress/stop reporting (no-op when `incognito: true`)
- `GET /api/library/favorites` - List server-side VRPossible SQLite Favorites (`/config/vrpossible.db`)
- `POST /api/library/favorites` - Save an item to server-side SQLite Favorites
- `DELETE /api/library/favorites/{item_id}` - Remove an item from server-side SQLite Favorites

### Authentication (`/api/auth`)
- `GET /api/auth/status` - Active auth mode, login state, guest eligibility, `RESET_AUTH` banner flag, and unprotected warning state
- `POST /api/auth/login` - Authenticate via Media Server pass-through, Local SQLite, or PIN (with per-IP rate limiting and `HttpOnly` session cookie)
- `POST /api/auth/logout` - Revoke active server-side session and clear cookie
- `POST /api/auth/setup` - Configure auth mode (`media_server`, `local_sqlite`, `pin`, or `none`), local `/media` protection, and Remember Me policy
- `POST /api/auth/dismiss-warning` - Persist dismissal of the unprotected server warning
- `GET/POST/DELETE /api/auth/users` - Admin-only Local SQLite user management

### Legal & `.well-known`
- `GET /.well-known/security.txt` - RFC 9116 vulnerability disclosure metadata
- `GET /privacy`, `/terms`, `/cookie`, `/retention`, `/security`, `/accessibility` (also `.html`) - Self-hosted compliance and WCAG 2.1 AA accessibility pages

### Setup Wizard (`/api/wizard`)
- `GET /api/wizard/status` - TLS state and detected host IPs
- `GET /api/wizard/ca.crt` - Download persistent Local Root CA certificate
- `POST /api/wizard/tls/digitalocean` - Provision Let's Encrypt cert via DigitalOcean DNS-01
- `POST /api/wizard/tls/letsencrypt-dns/start|verify|cancel` - Standard Let's Encrypt manual DNS-01
- `POST /api/wizard/tls/letsencrypt-http` - Standard Let's Encrypt HTTP-01
- `POST /api/wizard/tls/custom` - Validate and install custom PEM cert/key
- `POST /api/wizard/tls/local-ca` - Enable offline Local Root CA
- `POST /api/wizard/complete` - Mark wizard complete and save optional media server settings

## Python Module Reference

::: app.config
::: app.tls_manager
::: app.services.auth_manager
::: app.services.media_server
::: app.services.nfo_parser
::: app.services.bif_reader
::: app.services.standalone_builder
