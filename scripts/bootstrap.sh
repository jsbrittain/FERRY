#!/usr/bin/env bash
set -euo pipefail

# bootstrap.sh — platform bootstrap
#
# Assumes application configuration has already been initialised
# (run init-config.sh first).  Brings the platform into an operational
# state by building images, starting services, and running migrations.
# It does NOT seed users, terms, or any other application state.
#
# Idempotent.  Safe to run multiple times.
#
# Environment contract:
#   - .env exists with required secrets (run init-config.sh if not).
#   - Current directory is the repository root.
#   - Docker and Docker Compose are available.
#   - Infrastructure provisioning has completed — storage directories
#     (/var/lib/ferry/...) exist with correct ownership.

if [ ! -f .env ]; then
    echo "ERROR: Configuration has not been initialised." >&2
    echo "" >&2
    echo "Run the installation lifecycle or initialise configuration with:" >&2
    echo "" >&2
    echo "  ./scripts/init-config.sh" >&2
    exit 1
fi

# Deployment builds the production backend image (runtime dependencies only).
# CI and local development set FERRY_BACKEND_TARGET=development so the running
# container also carries the test tooling.
export FERRY_BACKEND_TARGET="${FERRY_BACKEND_TARGET:-production}"

# Materialise runtime environment from execution context.
# Ensures PUBLIC_URL_HOST is available for docker compose --env-file.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
"$SCRIPT_DIR/prepare-env.sh"

###############################################################################
# 1. Discover deployment environment
###############################################################################
if command -v getent &>/dev/null; then
  DOCKER_GID="$(getent group docker | cut -d: -f3)"
  if [ -z "$DOCKER_GID" ]; then
    echo "ERROR: Docker group not found. Is Docker installed?"
    exit 1
  fi
elif [[ "$(uname)" == "Darwin" ]]; then
  # Docker Desktop on macOS: socket permissions vary; use the socket's group.
  DOCKER_GID=$(stat -f '%g' /var/run/docker.sock 2>/dev/null || echo "0")
else
  echo "ERROR: Cannot determine Docker group ID."
  exit 1
fi
export DOCKER_GID
echo "Docker group GID: $DOCKER_GID"

# Persist DOCKER_GID to .env so that all subsequent docker compose
# invocations (clean-db, CI, etc.) automatically consume it.
if grep -q "^DOCKER_GID=" .env 2>/dev/null; then
  sed -i.bak "s|^DOCKER_GID=.*|DOCKER_GID=$DOCKER_GID|" .env && rm -f .env.bak
else
  echo "DOCKER_GID=$DOCKER_GID" >> .env
fi

###############################################################################
# 3. Set HOST_DATA_ROOT for Docker-outside-of-Docker bind mounts
###############################################################################
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
export HOST_DATA_ROOT="${HOST_DATA_ROOT:-${REPO_ROOT}/resources}"
export HOST_RESOURCE_MANIFEST_DIR="${HOST_RESOURCE_MANIFEST_DIR:-${REPO_ROOT}/resources}"

###############################################################################
# 4. Derive PUBLIC_URL_HOST from PUBLIC_URL for Caddy
#     PUBLIC_URL_HOST is exported as a runtime environment variable only —
#     never stored in .env. The direction of dependency is:
#       PUBLIC_URL (config) → PUBLIC_URL_HOST (derived) → Caddy
###############################################################################
if [ -f .ferry-context ]; then
    ctx_url="$(sed -n 's/^FERRY_REACHABLE_URL=//p' .ferry-context 2>/dev/null || true)"
    if [ -n "$ctx_url" ]; then
        PUBLIC_URL="$ctx_url"
    fi
fi
if [ -z "${PUBLIC_URL:-}" ]; then
    PUBLIC_URL="$(sed -n 's/^PUBLIC_URL=//p' .env 2>/dev/null || true)"
fi
PUBLIC_URL="${PUBLIC_URL:-https://localhost}"
# Strip scheme and port to extract bare hostname
PUBLIC_URL_HOST="${PUBLIC_URL#https://}"
PUBLIC_URL_HOST="${PUBLIC_URL_HOST#http://}"
PUBLIC_URL_HOST="${PUBLIC_URL_HOST%%:*}"
echo "Public URL: $PUBLIC_URL (hostname: $PUBLIC_URL_HOST)"

###############################################################################
# 5. Verify/fallback-provision the workflow execution runtime
#     Sysbox is installed by guest provisioning (vm/cloud-init.yaml) and gives
#     a job container its own Docker daemon, which is how the Nextflow class
#     spawns task containers without a host socket or privileged mode. This is
#     the fallback for remote hosts, upgrades and older guests. It may restart
#     Docker, so it runs before services start.
###############################################################################
run_sysbox_setup() {
    if [ "$(id -u)" -eq 0 ]; then
        "$SCRIPT_DIR/setup-sysbox.sh"
    elif sudo -n true 2>/dev/null; then
        sudo -n "$SCRIPT_DIR/setup-sysbox.sh"
    else
        echo "  [WARN] Sysbox is not installed and sudo is not available non-interactively." >&2
        echo "         The Nextflow execution class will not run until it is installed:" >&2
        echo "           sudo ./scripts/setup-sysbox.sh" >&2
    fi
}
echo "Provisioning the workflow execution runtime..."
run_sysbox_setup

###############################################################################
# 5a. Provision foreign-architecture emulation
#     Emulation is enabled by default because the supported artic-network
#     pipelines include amd64-only images on arm64 guests. A host that only
#     permits native images can set EXECUTION_EMULATION_ENABLED=false.
###############################################################################
run_emulation_setup() {
    local enabled
    # An explicit environment override wins (used by native CI, which does not
    # run the Sysbox workflow class and cannot install QEMU on the runner).
    enabled="${EXECUTION_EMULATION_ENABLED:-}"
    if [ -z "$enabled" ]; then
        enabled="$(sed -n 's/^EXECUTION_EMULATION_ENABLED=//p' .env 2>/dev/null | tail -1)"
    fi
    if [ "${enabled:-true}" = "false" ]; then
        echo "  Emulation disabled by host configuration; skipping QEMU setup."
        return
    fi
    if [ "$(uname -s)" != "Linux" ]; then
        echo "  [WARN] Emulation provisioning is host-Linux only; skipping on this platform." >&2
        return
    fi
    if [ "$(id -u)" -eq 0 ]; then
        "$SCRIPT_DIR/setup-emulation.sh"
    elif sudo -n true 2>/dev/null; then
        sudo -n "$SCRIPT_DIR/setup-emulation.sh"
    else
        echo "  [WARN] Emulation is enabled but sudo is not available non-interactively." >&2
        echo "         Install with: sudo ./scripts/setup-emulation.sh" >&2
    fi
}
echo "Provisioning foreign-architecture emulation..."
run_emulation_setup

###############################################################################
# 5b. Provision the quota-enabled execution scratch filesystem
#     The host provisioner creates per-job XFS project quotas; the worker only
#     mounts the resulting directories and never needs host-root capabilities.
###############################################################################
run_storage_setup() {
    if [ "$(uname -s)" != "Linux" ] || ! command -v systemctl >/dev/null 2>&1; then
        echo "  [WARN] Scratch provisioning is host-Linux only; skipping on this platform." >&2
        return
    fi
    if [ "$(id -u)" -eq 0 ]; then
        "$SCRIPT_DIR/setup-storage.sh"
    elif sudo -n true 2>/dev/null; then
        sudo -n "$SCRIPT_DIR/setup-storage.sh"
    else
        echo "  [WARN] Scratch provisioning requires root and sudo is unavailable." >&2
        echo "         Run: sudo ./scripts/setup-storage.sh" >&2
    fi
}
echo "Provisioning execution scratch..."
run_storage_setup

###############################################################################
# 6. Build Docker images
###############################################################################
echo "Building application images..."
docker compose --env-file ./.env --env-file ./.ferry-compose.env build

echo "Building analysis container images..."
# The image tag is the runtime version and lives in the environment's manifest;
# it is not derived here. A rebuilt runtime must carry a new tag, because the
# tag is part of the execution-image cache key.
#
# Build policy: mirror app/builders/sandbox.py. `docker build` exposes the
# network policy but not build-container memory/CPU limits. Runtime images are
# built on the local daemon (the one the worker uses), so BUILD_DOCKER_HOST
# applies only to per-bundle builds, not to provisioning.
#
# The docker build CLI uses BuildKit, which accepts none/host/default but not
# bridge or a custom network name for a single build. Apply what it supports
# and warn for the rest rather than failing the install.
BUILD_NETWORK_MODE="$(sed -n 's/^BUILD_NETWORK_MODE=//p' .env 2>/dev/null | tail -1)"
BUILD_NETWORK_MODE="${BUILD_NETWORK_MODE:-bridge}"
BUILD_NETWORK_ARG=""
case "$BUILD_NETWORK_MODE" in
    ""|bridge|default) ;;
    none|host) BUILD_NETWORK_ARG="--network $BUILD_NETWORK_MODE" ;;
    *)
        echo "  WARNING: BuildKit cannot apply network '$BUILD_NETWORK_MODE' to a single build." >&2
        echo "           Runtime images will use the default build network." >&2
        ;;
esac
_context_sha() {
    (
        cd "$1" &&
            find . -type f ! -name '*.md' ! -name 'manifest.yaml' -print0 |
            sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16
    )
}

for dir in "$REPO_ROOT"/execution-environments/*/; do
    manifest="$dir/manifest.yaml"
    tag="$(sed -n 's/^image_reference:[[:space:]]*"\([^"]*\)"[[:space:]]*$/\1/p' "$manifest" | head -1)"
    if [ -z "$tag" ]; then
        echo "ERROR: no image_reference in $manifest" >&2
        exit 1
    fi

    sha="$(_context_sha "$dir")"
    previous="$(docker image inspect --format '{{ index .Config.Labels "ferry.context-sha" }}' "$tag" 2>/dev/null || true)"
    if [ "$previous" = "<no value>" ]; then
        previous=""
    fi
    if [ -n "$previous" ] && [ "$previous" != "$sha" ]; then
        echo "  WARNING: $tag already exists with different content ($previous -> $sha)."
        echo "           Bump image_reference in $manifest if this is a new runtime."
    fi

    echo "  Building $tag..."
    docker build $BUILD_NETWORK_ARG \
        --label "ferry.context-sha=$sha" -t "$tag" "$dir"
done

###############################################################################
# 7. Provision application storage
###############################################################################
mkdir -p /var/lib/ferry/bundles /var/lib/ferry/outputs /var/lib/ferry/releases

# Backup archives are written by the maintenance account, not by root. Create
# the directory with that ownership so `make backup` works as the orchestration
# user (scripts/platform.sh run). Hosts without that account (native CI) need
# nothing: their backups go wherever BACKUP_DIR points.
BACKUP_OWNER="${FERRY_BACKUP_OWNER:-ferry}"
if id "$BACKUP_OWNER" >/dev/null 2>&1; then
    if [ "$(id -u)" -eq 0 ]; then
        install -d -o "$BACKUP_OWNER" -g "$BACKUP_OWNER" -m 0750 /var/backups/ferry
    elif sudo -n true 2>/dev/null; then
        sudo -n install -d -o "$BACKUP_OWNER" -g "$BACKUP_OWNER" -m 0750 /var/backups/ferry
    else
        echo "  [WARN] cannot provision /var/backups/ferry for ${BACKUP_OWNER}." >&2
        echo "         Run: sudo install -d -o ${BACKUP_OWNER} -g ${BACKUP_OWNER} -m 0750 /var/backups/ferry" >&2
    fi
fi

###############################################################################
# 8. Generate TLS certificates if not present
#     If mkcert has already generated trusted certificates (via make certs or
#     setup-certs.sh), they are reused.  Otherwise, self-signed certificates
#     are generated for CI and environments without mkcert.
###############################################################################
if [ ! -f "certs/${PUBLIC_URL_HOST}.pem" ]; then
  echo "Generating self-signed certificate for: $PUBLIC_URL_HOST"
  mkdir -p certs
  openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
    -keyout "certs/${PUBLIC_URL_HOST}-key.pem" \
    -out "certs/${PUBLIC_URL_HOST}.pem" \
    -subj "/CN=${PUBLIC_URL_HOST}" 2>/dev/null
  echo "Certificate generated: certs/${PUBLIC_URL_HOST}.pem"
fi

###############################################################################
# 9. Start services
###############################################################################
echo "Starting services..."
docker compose --env-file ./.env --env-file ./.ferry-compose.env up -d

###############################################################################
# 10. Wait for PostgreSQL
###############################################################################
echo "Waiting for PostgreSQL..."
until docker compose exec -T postgres pg_isready -U ferry 2>/dev/null; do
  sleep 2
done
echo "PostgreSQL is ready."

###############################################################################
# 11. Wait for backend API to be ready
###############################################################################
echo "Waiting for backend API..."
until docker compose exec -T backend python3 -c "
import http.client, json
c = http.client.HTTPConnection('localhost', 8000, timeout=5)
c.request('GET', '/api/health')
r = c.getresponse()
assert r.status == 200
assert json.loads(r.read())['status'] == 'ok'
" 2>/dev/null; do
  sleep 2
done
echo "Backend API is ready."

###############################################################################
# 12. Health check
###############################################################################
echo "Running health checks..."
./scripts/healthcheck.sh

echo ""
echo "=== FERRY platform boot complete ==="
