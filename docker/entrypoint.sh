#!/usr/bin/env bash
set -euo pipefail

PUID="${PUID:-99}"
PGID="${PGID:-100}"
UMASK_VAL="${UMASK:-0022}"
CONFIG_DIR="${CONFIG_DIR:-/config}"

umask "${UMASK_VAL}"

mkdir -p "${CONFIG_DIR}/certs/local" \
         "${CONFIG_DIR}/certs/custom" \
         "${CONFIG_DIR}/certs/letsencrypt" \
         /tmp/certbot-work \
         /tmp/certbot-logs \
         /tmp/vrpossible-acme-webroot

# Ensure Unraid/host PUID:PGID owns /config and temp work dirs
if [ "$(id -u)" -eq 0 ]; then
  chown -R "${PUID}:${PGID}" "${CONFIG_DIR}" /tmp/certbot-work /tmp/certbot-logs /tmp/vrpossible-acme-webroot
  exec gosu "${PUID}:${PGID}" /opt/venv/bin/python -m app.main
else
  exec /opt/venv/bin/python -m app.main
fi
