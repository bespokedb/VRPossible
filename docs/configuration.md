# Configuration & TLS

All optional environment variables default to blank and seed initial configuration on first boot. Values saved in the web UI are persisted to `/config/settings.json` (`0600` permissions) and take precedence across container restarts; infrastructure variables (ports, paths, `PLATFORM`, `TRAEFIK_ENABLED`) are always controlled by environment variables.

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `PLATFORM` | `generic` | Host platform label (`unraid`, `truenas`, `zimaos`, `generic`) |
| `PUID` / `PGID` / `UMASK` | `99` / `100` / `0022` | Runtime user, group, and umask applied by `docker/entrypoint.sh` |
| `FRONTEND_HTTPS_PORT` | `443` | Internal HTTPS listen port (Post-Quantum TLS 1.3 ML-KEM + 256-bit AEAD, HSTS enabled) |
| `HTTP_PORT` | `80` | Internal HTTP port - **100% off** unless `TRAEFIK_ENABLED=true` / `TLS_MODE=traefik` (`certbot --standalone` binds ephemerally only during HTTP-01) |
| `TRAEFIK_ENABLED` | `false` | Set `true` only when Traefik terminates TLS and proxies to port 80 |
| `MEDIA_SERVER` | *(blank)* | Media server type: `Emby` or `Jellyfin` |
| `MEDIA_SERVER_URL` | *(blank)* | Base URL of Emby or Jellyfin server |
| `MEDIA_SERVER_KEY` | *(blank)* | Server API key (never exposed to browser clients) |
| `MEDIA_PATH_MAP` | *(blank)* | Comma-separated `remote_prefix:local_prefix` mappings onto `/media` |
| `TLS_DOMAIN` | *(blank)* | Domain for Let's Encrypt issuance |
| `LETSENCRYPT_EMAIL` | *(blank)* | Registration email for Let's Encrypt |
| `DO_API_TOKEN` | *(blank)* | DigitalOcean API token for unattended DNS-01 provisioning |

## TLS Provisioning Modes

1. **Traefik Termination**: Detected automatically via `X-Forwarded-Proto: https`.
2. **DigitalOcean DNS-01**: If `TLS_DOMAIN`, `LETSENCRYPT_EMAIL`, and `DO_API_TOKEN` are set at boot (or entered in the setup wizard), `certbot-dns-digitalocean` issues and renews certificates under `/config/certs/letsencrypt/`.
3. **Standard Let's Encrypt**: When DigitalOcean is not used, the wizard supports both manual DNS-01 (`_acme-challenge` TXT record) and HTTP-01 (`/.well-known/acme-challenge/`).
4. **Custom PEM Upload**: Validates keypair match via `cryptography` and stores files in `/config/certs/custom/`.
5. **Local Root CA**: Generates a persistent offline Root CA and SAN leaf certificate in `/config/certs/local/` with a downloadable `/api/wizard/ca.crt`.

## Emergency Admin / Auth Lockout Recovery

Authentication (`media_server`, `local_sqlite`, or `pin`) is configured through the in-app Auth Setup Wizard and stored in `/config/vrpossible.db` (`0600`). To recover from a forgotten admin password or PIN, manually add the environment variable `RESET_AUTH=true` (intentionally omitted from all default templates) and restart the container once.

> [!CAUTION]
> **DESTRUCTIVE ON EVERY RESTART:** Leaving `RESET_AUTH=true` set will **permanently wipe all local SQLite users, PINs, and active sessions on every container restart**. Remove `RESET_AUTH` immediately after regaining access.
