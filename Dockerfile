# syntax=docker/dockerfile:1.7

# Stage 1: build Python venv (with Certbot + DigitalOcean DNS plugin) and fetch vendored UI assets
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    libffi-dev \
    libssl-dev \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt /tmp/requirements.txt
RUN pip install --upgrade pip \
    && pip install -r /tmp/requirements.txt certbot certbot-dns-digitalocean

# Bundle pinned frontend assets into the image and verify SHA-256 checksums (zero runtime CDN contact)
RUN mkdir -p /build/vendor \
    && curl -fsSL "https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js" -o /build/vendor/three.min.js \
    && curl -fsSL "https://vjs.zencdn.net/7.21.1/video.min.js" -o /build/vendor/video.min.js \
    && curl -fsSL "https://vjs.zencdn.net/7.21.1/video-js.css" -o /build/vendor/video-js.min.css \
    && curl -fsSL "https://unpkg.com/@videojs/themes@1.0.1/dist/fantasy/index.css" -o /build/vendor/videojs-fantasy.css \
    && printf '%s\n' \
       '9274bbcec8d96168626c732b5d31c775aa8cfb7eaa0599bec0c175908a2c1ce2  /build/vendor/three.min.js' \
       '78ec90aeeb78b54c0c38b2011a7908947143b4c5f70123f48f252dca2510c25e  /build/vendor/video.min.js' \
       'a600e503fc0dcb171bd2ce6b639bbb5cf35b91ccc3c045324a7a4e2603683a0f  /build/vendor/video-js.min.css' \
       '31e16f315704f3bcc9a44356c18082654a402d9a3cdb13443949b0ebda2d1698  /build/vendor/videojs-fantasy.css' \
       | sha256sum -c -

# Stage 2: slim runtime image
FROM python:3.12-slim AS runtime

LABEL org.opencontainers.image.source="https://github.com/bespokedb/VRPossible" \
      org.opencontainers.image.url="https://github.com/bespokedb/VRPossible" \
      org.opencontainers.image.icon="https://raw.githubusercontent.com/bespokedb/VRPossible/main/assets/icon.png" \
      org.opencontainers.image.title="VRPossible" \
      org.opencontainers.image.description="Universal multi-arch browser VR video player for Unraid, TrueNAS SCALE, and ZimaOS with Emby/Jellyfin, .bif/.nfo, auth & Let's Encrypt" \
      org.opencontainers.image.vendor="BespokeDB" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    OPENSSL_CONF=/etc/ssl/vrpossible-pqc.cnf \
    PUID=99 \
    PGID=100 \
    UMASK=0022 \
    PLATFORM=generic \
    CONFIG_DIR=/config \
    MEDIA_DIR=/media \
    FRONTEND_HTTPS_PORT=443 \
    HTTP_PORT=80 \
    TRAEFIK_ENABLED=false \
    MEDIA_SERVER="" \
    MEDIA_SERVER_URL="" \
    MEDIA_SERVER_KEY="" \
    MEDIA_PATH_MAP="" \
    TLS_DOMAIN="" \
    LETSENCRYPT_EMAIL="" \
    DO_API_TOKEN=""

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    gosu \
    iproute2 \
    libcap2-bin \
    && rm -rf /var/lib/apt/lists/* \
    && setcap 'cap_net_bind_service=+ep' "$(readlink -f /usr/local/bin/python3)"

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY app/ /app/app/
COPY --from=builder /build/vendor/ /app/app/static/vendor/
COPY docker/vrpossible-pqc.cnf /etc/ssl/vrpossible-pqc.cnf
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh \
    && mkdir -p /config /media

VOLUME ["/config", "/media"]

# 443 = Primary HTTPS WebUI; 80 = Traefik backend / LE HTTP-01 only
EXPOSE 443 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,ssl,urllib.request; p=os.environ.get('FRONTEND_HTTPS_PORT','443'); ctx=ssl._create_unverified_context(); r=urllib.request.urlopen(f'https://127.0.0.1:{p}/api/system/health', context=ctx, timeout=4); assert r.status==200"

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
