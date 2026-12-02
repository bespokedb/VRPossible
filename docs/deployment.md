# Deployment

A single multi-arch image (`ghcr.io/bespokedb/vrpossible:latest`) runs across Unraid, TrueNAS SCALE, ZimaOS/CasaOS, and standard Docker hosts. All container paths are fixed at `/config` (read-write) and `/media` (read-only); permissions are controlled via `PUID`, `PGID`, and `UMASK`.

## Unraid

Template: `deploy/unraid/vrpossible.xml`

1. Copy `deploy/unraid/vrpossible.xml` to `/boot/config/plugins/dockerMan/templates-user/my-vrpossible.xml` or import its raw GitHub URL.
2. Select your media sub-folder under `/mnt/user/` for `/media`.
3. Choose networking:
   - **`Custom: br0` / `br1` (static IP)**: Container binds directly to port `443` (`https://<STATIC_IP>`).
   - **`bridge`**: Maps host port `8443` to container port `443` (`https://<UNRAID_IP>:8443`).
4. Leave `PLATFORM=unraid`, `PUID=99`, `PGID=100`.

## TrueNAS SCALE

Template: `deploy/truenas/docker-compose.yml`

1. In TrueNAS SCALE, open **Apps -> Discover Apps -> Install via YAML**.
2. Paste `deploy/truenas/docker-compose.yml` (`PLATFORM=truenas`, `PUID=568`, `PGID=568`).
3. Update the ZFS host paths for `/config` and `/media` and verify UID `568` permissions.

## ZimaOS / CasaOS

Template: `deploy/zimaos/docker-compose.yml`

1. Open **App Store -> Custom Install -> Import** and load `deploy/zimaos/docker-compose.yml`.
2. Verify the `/DATA/AppData/vrpossible/config` and `/media/ZimaOS-HD/Media/Movies` mounts (`PLATFORM=zimaos`, `PUID=1000`, `PGID=1000`).

## Traefik Reverse Proxy

Set both `TRAEFIK_ENABLED=true` and the container label `traefik.enable=true`, and update `traefik.http.routers.vrpossible.rule` to your hostname. When `TRAEFIK_ENABLED=true`, VRPossible opens internal port `80` for Traefik's `X-Forwarded-Proto: https` traffic, attaches HSTS headers, and skips the first-startup TLS wizard. Outside Traefik mode, port `80` remains completely disabled (100% off).
