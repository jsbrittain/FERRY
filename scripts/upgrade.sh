#!/usr/bin/env bash
set -euo pipefail

FERRY_HOME="${FERRY_HOME:-/opt/ferry}"
COMPOSE_FILE="${FERRY_HOME}/docker-compose.yml"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$FERRY_HOME"

# Docker Compose needs the materialised runtime environment, not just .env:
# PUBLIC_URL_HOST (derived from the execution context) is what Caddy uses to
# find its certificate. Bootstrap does this too; omitting it here made the
# reverse proxy fall back to "localhost" and refuse to start after an upgrade.
"$SCRIPT_DIR/prepare-env.sh" 2>/dev/null || true
COMPOSE=(docker compose --env-file ./.env --env-file ./.ferry-compose.env -f "$COMPOSE_FILE")

# Parse --no-backup flag
SKIP_BACKUP=false
while [ $# -gt 0 ]; do
  case "$1" in
    --no-backup)
      SKIP_BACKUP=true
      shift
      ;;
    -*)
      echo "Usage: $0 [--no-backup]"
      echo ""
      echo "  --no-backup    Skip pre-upgrade backup (not recommended)"
      exit 1
      ;;
    *)
      break
      ;;
  esac
done

echo "=== FERRY Upgrade ==="

if [ ! -d "$FERRY_HOME/.git" ]; then
  echo "Error: $FERRY_HOME is not a git repository."
  echo "Run install.sh first."
  exit 1
fi

cd "$FERRY_HOME"

# Create a pre-upgrade backup unless explicitly skipped
if [ "$SKIP_BACKUP" = false ]; then
  echo "Creating pre-upgrade backup..."
  if ./scripts/backup.sh; then
    echo "Pre-upgrade backup completed."
  else
    echo ""
    echo "ERROR: Pre-upgrade backup failed."
    echo ""
    echo "The upgrade cannot proceed without a recent backup."
    echo "If the database migration fails, there will be no recovery path."
    echo ""
    echo "To create a backup manually and retry:"
    echo "  make backup && make upgrade"
    echo ""
    echo "To bypass this check (not recommended):"
    echo "  make upgrade ARGS=--no-backup"
    exit 1
  fi
else
  echo "Skipping pre-upgrade backup (--no-backup specified)."
fi

# Pull latest code
echo "Pulling latest code..."
git fetch origin
git checkout main
git pull origin main

# Ensure the workflow execution runtime is present (and current)
echo "Checking the workflow execution runtime..."
if ! docker info 2>/dev/null | grep -q "sysbox-runc"; then
  if [ "$(id -u)" -eq 0 ]; then
    ./scripts/setup-sysbox.sh
  elif sudo -n true 2>/dev/null; then
    sudo -n ./scripts/setup-sysbox.sh
  else
    echo "  [WARN] Sysbox is not registered with Docker; the Nextflow execution" >&2
    echo "         class will not run. Install it with:" >&2
    echo "           sudo ./scripts/setup-sysbox.sh" >&2
  fi
fi

# Ensure foreign-architecture emulation is present when enabled.
EMULATION_ENABLED="${EXECUTION_EMULATION_ENABLED:-}"
if [ -z "$EMULATION_ENABLED" ]; then
  EMULATION_ENABLED="$(sed -n 's/^EXECUTION_EMULATION_ENABLED=//p' .env 2>/dev/null | tail -1)"
fi
if [ "${EMULATION_ENABLED:-true}" != "false" ]; then
  echo "Checking foreign-architecture emulation..."
  if [ ! -e /proc/sys/fs/binfmt_misc/qemu-x86_64 ]; then
    if [ "$(id -u)" -eq 0 ]; then
      ./scripts/setup-emulation.sh
    elif sudo -n true 2>/dev/null; then
      sudo -n ./scripts/setup-emulation.sh
    else
      echo "  [WARN] Emulation is enabled but QEMU is not installed." >&2
      echo "         Install with: sudo ./scripts/setup-emulation.sh" >&2
    fi
  fi
fi

# Rebuild application images
echo "Rebuilding application images..."
# The scratch provisioner is a host service installed from this repository, and
# it owns the directory layout executions mount. It must match the worker, so it
# is reinstalled and restarted before the new containers start — a stale
# provisioner would leave every execution failing on its scratch directories.
if [ "$(id -u)" -eq 0 ]; then
  "$SCRIPT_DIR/setup-storage.sh"
elif sudo -n true 2>/dev/null; then
  sudo -n "$SCRIPT_DIR/setup-storage.sh"
else
  echo "WARNING: cannot refresh the scratch provisioner without root." >&2
  echo "         Run: sudo ./scripts/setup-storage.sh before submitting work." >&2
fi

"${COMPOSE[@]}" build

# Rebuild analysis container images
echo "Rebuilding analysis container images..."
for dir in execution-environments/*/; do
    tag="ferry/$(basename "$dir"):latest"
    echo "  Building $tag..."
    docker build -t "$tag" "$dir"
done

# Restart services
echo "Restarting services..."
"${COMPOSE[@]}" up -d

# Wait for database
echo "Waiting for PostgreSQL..."
until "${COMPOSE[@]}" exec -T postgres pg_isready -U ferry 2>/dev/null; do
  sleep 2
done

# Run migrations
echo "Running database migrations..."
"${COMPOSE[@]}" exec -T backend alembic upgrade head

# Health check
echo "Running health checks..."
./scripts/healthcheck.sh

echo ""
echo "=== FERRY upgrade complete ==="
