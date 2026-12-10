<p align="center">
  <img src="https://raw.githubusercontent.com/bespokedb/VRPossible/main/assets/icon.png" alt="VRPossible Logo" width="96" />
</p>

# 🐳 VRPossible Docker Container Configuration

<p align="center">
  <img src="https://img.shields.io/badge/Image-ghcr.io%2Fbespokedb%2Fvrpossible-2496ED?style=flat&logo=docker&logoColor=white" alt="Docker Image" />
  <img src="https://img.shields.io/badge/Arch-amd64_%7C_arm64-111111?style=flat&logo=linux&logoColor=white" alt="Multi-Arch" />
  <img src="https://img.shields.io/badge/Unraid-Ready-F15A2C?style=flat&logo=unraid&logoColor=white" alt="Unraid Ready" />
  <img src="https://img.shields.io/badge/TrueNAS_SCALE-Ready-0095D5?style=flat&logo=truenas&logoColor=white" alt="TrueNAS SCALE Ready" />
  <img src="https://img.shields.io/badge/ZimaOS-Ready-111111?style=flat&logo=docker&logoColor=white" alt="ZimaOS Ready" />
  <a href="README.md"><img src="https://img.shields.io/badge/Back_to-README-555555?style=flat&logo=github&logoColor=white" alt="Back to README" /></a>
</p>

One universal multi-arch OCI image (`ghcr.io/bespokedb/vrpossible:latest` - `linux/amd64` + `linux/arm64`) runs identically across **Unraid**, **TrueNAS SCALE**, **ZimaOS / CasaOS**, and standard Docker hosts using static internal paths (`/config`, `/media`) and configurable `PUID`/`PGID` + `PLATFORM`.

---

## ⚙️ Complete Container Configuration Table

All optional environment variables default to blank and seed initial configuration on first boot. Interactive edits saved in the web UI are persisted to `/config/settings.json` (`0600` permissions) and take precedence across container restarts (while infrastructure variables like ports, paths, `PLATFORM`, and `TRAEFIK_ENABLED` are always controlled by Docker env vars).

| Type | Setting / Key | Default | Required | Description |
| :--- | :--- | :--- | :---: | :--- |
| **Port** | `443/tcp` (`HTTPS WebUI Port`) | `8443` (bridge) / `443` (`br0`/`br1`) | Yes | Primary HTTPS WebUI & streaming port (Post-Quantum TLS 1.3 ML-KEM + 256-bit AEAD, HSTS enabled) |
| **Port** | `80/tcp` (`HTTP WebUI Port`) | `8080` *(unused by default)* | No | **100% off by default**; only bound when `TRAEFIK_ENABLED=true` / `TLS_MODE=traefik` (or ephemerally by `certbot --standalone` during HTTP-01) |
| **Volume** | `/config` | Unraid: `/mnt/user/appdata/vrpossible` • TrueNAS: `/mnt/<pool>/apps/vrpossible/config` • ZimaOS: `/DATA/AppData/vrpossible/config` | Yes | Persistent `settings.json` and TLS certificates (`rw`) |
| **Volume** | `/media` | Unraid: `/mnt/user/` • TrueNAS: `/mnt/<pool>/media` • ZimaOS: `/media/ZimaOS-HD/Media/Movies` | No | Local VR media, `.nfo`, and `.bif` files (`ro`) |
| **Env** | `PLATFORM` | `generic` | No | Host NAS platform label (`unraid`, `truenas`, `zimaos`, `generic`) |
| **Env** | `PUID` | `99` | No | Runtime user ID (`99` Unraid, `568` TrueNAS, `1000` ZimaOS) |
| **Env** | `PGID` | `100` | No | Runtime group ID (`100` Unraid, `568` TrueNAS, `1000` ZimaOS) |
| **Env** | `UMASK` | `0022` | No | Default file creation mask |
| **Env** | `FRONTEND_HTTPS_PORT` | `443` | No | Internal container HTTPS listen port |
| **Env** | `HTTP_PORT` | `80` | No | Internal HTTP port for Traefik backend or ephemeral LE HTTP-01 (`0` disables) |
| **Env** | `TRAEFIK_ENABLED` | `false` | No | Set `true` **only** when Traefik terminates TLS and proxies to container port `80` |
| **Env** | `MEDIA_SERVER` | *(blank)* | No | Media server type: `Emby` or `Jellyfin` |
| **Env** | `MEDIA_SERVER_URL` | *(blank)* | No | Base URL of your Emby or Jellyfin server (e.g., `http://192.168.1.50:8096`) |
| **Env** | `MEDIA_SERVER_KEY` | *(blank)* | No | API key generated in Emby or Jellyfin (never exposed to browser clients) |
| **Env** | `MEDIA_PATH_MAP` | *(blank)* | No | Comma-separated `remote_prefix:local_prefix` path map for direct `/media` reads (e.g., `/data/vr:/media/vr`) |
| **Env** | `TLS_MODE` | `auto` | No | TLS mode (`auto`, `digitalocean`, `letsencrypt_http`, `letsencrypt_dns`, `custom`, `local_ca`, `traefik`) |
| **Env** | `TLS_DOMAIN` | *(blank)* | No | Domain for Let's Encrypt issuance (leave blank to use First-Startup Wizard) |
| **Env** | `LETSENCRYPT_EMAIL` | *(blank)* | No | Registration and expiry notice email for Let's Encrypt |
| **Env** | `DO_API_TOKEN` | *(blank)* | No | DigitalOcean API token for unattended DNS-01 provisioning |
| **Env** | `LETSENCRYPT_STAGING` | `false` | No | Set `true` to test against Let's Encrypt staging CA |
| **Env** | `DEFAULT_HARDWARE_PROFILE` | `auto` | No | Default GPU profile preset (`auto`, `apple_m5_m6`, `apple_m1_m4`, `dgpu`, `igpu_post_arc`, `igpu_pre_arc`, `vr_headset`, `mobile`, `maxed_out`) |
| **Env** | `ENABLE_WEBXR` | `false` | No | Enable opt-in `Enter VR` WebXR headset button by default |
| **Label** | `traefik.enable` | `false` | No | Enable Traefik routing for this container (also set `TRAEFIK_ENABLED=true`) |
| **Label** | `traefik.http.routers.vrpossible.rule` | `` Host(`vr.example.io`) `` | No | Traefik host routing rule |
| **Label** | `traefik.http.routers.vrpossible.entrypoints` | `websecure` | No | Traefik HTTPS entrypoint name |
| **Label** | `traefik.http.routers.vrpossible.tls` | `true` | No | Enable TLS termination on the Traefik router |
| **Label** | `traefik.http.services.vrpossible.loadbalancer.server.port` | `80` | No | Internal backend port Traefik forwards HTTPS-terminated requests to |

---

## 🚀 Platform Quick-Start Guides

### Unraid ([`deploy/unraid/vrpossible.xml`](deploy/unraid/vrpossible.xml))
1. Copy [`deploy/unraid/vrpossible.xml`](deploy/unraid/vrpossible.xml) to `/boot/config/plugins/dockerMan/templates-user/my-vrpossible.xml` (or paste its raw GitHub URL into Unraid **Docker → Add Container**).
2. Choose your VR media sub-folder under `/mnt/user/` for `/media`.
3. Configure your network mode:
   - **`Custom: br0 / br1` (Static IP)**: Container listens natively on **`443`** (`https://<STATIC_IP>`).
   - **`bridge` mode**: Maps host port **`8443`** → container **`443`** (`https://<UNRAID_IP>:8443`) to avoid conflicting with Unraid's WebGUI.
4. Optionally fill in `MEDIA_SERVER` (`Emby` or `Jellyfin`), `MEDIA_SERVER_URL`, `MEDIA_SERVER_KEY`, and TLS / Traefik settings.

### TrueNAS SCALE ([`deploy/truenas/docker-compose.yml`](deploy/truenas/docker-compose.yml))
1. Open the TrueNAS SCALE web UI and go to **Apps → Discover Apps → ⋮ → Install via YAML** (Custom App).
2. Paste [`deploy/truenas/docker-compose.yml`](deploy/truenas/docker-compose.yml) (pre-configured with `PLATFORM=truenas` and `PUID=568` / `PGID=568`).
3. Update the two host volume paths to match your ZFS datasets (e.g., `/mnt/tank/apps/vrpossible/config:/config` and `/mnt/tank/media:/media:ro`) and ensure UID `568` has read/write access to `/config` and read access to `/media`.
4. Deploy and open `https://<TRUENAS_IP>:8443`.

### ZimaOS / CasaOS ([`deploy/zimaos/docker-compose.yml`](deploy/zimaos/docker-compose.yml))
1. Open the ZimaOS / CasaOS dashboard and click **App Store → Custom Install → Import** (top-right YAML icon).
2. Paste or upload [`deploy/zimaos/docker-compose.yml`](deploy/zimaos/docker-compose.yml) (includes `x-casaos` metadata, `PLATFORM=zimaos`, and `PUID=1000` / `PGID=1000`).
3. Adjust `/DATA/AppData/vrpossible/config` and `/media/ZimaOS-HD/Media/Movies` if your VR library is on another drive or folder.
4. Click **Install** and launch VRPossible (`https://<ZIMAOS_IP>:8443`).

---

## 🚨 Emergency Admin / Auth Lockout Recovery

If you forget your Local SQLite admin password or PIN, you can force-reset authentication by manually adding a recovery environment variable that is **intentionally not included** in any default Docker template:

- Add `RESET_AUTH=true` to the container's environment variables and restart the container once.
- VRPossible will reset `auth_mode` to `none` and wipe `/config/vrpossible.db` so you can re-run the Auth Setup Wizard.

> [!CAUTION]
> **DESTRUCTIVE ON EVERY RESTART:** Leaving `RESET_AUTH=true` in your container configuration will **permanently wipe all local SQLite user accounts, PINs, and active login sessions every single time the Docker container restarts**. Remove `RESET_AUTH` immediately after regaining access!
