#!/bin/sh
# =============================================================================
# HiringWala — Certbot deploy-hook: reload Nginx after certificate renewal
# =============================================================================
# Install this script on the production host as the certbot deploy-hook:
#
#   sudo cp scripts/certbot-reload-hook.sh \
#       /etc/letsencrypt/renewal-hooks/deploy/hiringwala-reload.sh
#   sudo chmod +x \
#       /etc/letsencrypt/renewal-hooks/deploy/hiringwala-reload.sh
#
# Certbot runs all scripts in renewal-hooks/deploy/ automatically after a
# successful certificate renewal.  This script sends a SIGHUP to the Nginx
# master process inside the running container so it re-reads the renewed
# certificate files from the read-only /etc/letsencrypt mount without a
# container restart.
#
# See docs/tls-renewal.md for the full host-side setup and verification steps.
# =============================================================================

set -eu

CONTAINER="hiringwala_web"

# Verify that the target container is running before attempting a reload.
if ! docker ps --format "{{.Names}}" | grep -q "^${CONTAINER}$"; then
    echo "[certbot-reload-hook] ERROR: Container '${CONTAINER}' is not running. Skipping reload." >&2
    exit 1
fi

# Validate Nginx configuration inside the container before reloading.
# This prevents a bad config from causing a silent reload failure.
if ! docker exec "${CONTAINER}" nginx -t 2>&1; then
    echo "[certbot-reload-hook] ERROR: Nginx configuration test failed. Skipping reload." >&2
    exit 1
fi

# Signal Nginx to reload its configuration and re-open certificate files.
echo "[certbot-reload-hook] Reloading Nginx in container '${CONTAINER}' ..."
docker exec "${CONTAINER}" nginx -s reload
echo "[certbot-reload-hook] Reload signal sent successfully."
