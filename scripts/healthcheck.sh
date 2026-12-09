#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FERRY_HOME="${FERRY_HOME:-$(cd "$SCRIPT_DIR/.." && pwd)}"
COMPOSE_FILE="${FERRY_HOME}/docker-compose.yml"

echo "=== FERRY Health Check ==="

ERRORS=0

# Check Docker is running
if docker info >/dev/null 2>&1; then
  echo "  [PASS] Docker Engine"
else
  echo "  [FAIL] Docker Engine"
  ERRORS=$((ERRORS + 1))
fi

# Check the workflow execution runtime (Sysbox), used by the Nextflow class.
# Reported as a warning rather than a failure: the rest of the platform works
# without it. Guest provisioning installs the pinned version; bootstrap is the
# fallback for hosts that were provisioned before that.
SYSBOX_VERSION="${SYSBOX_VERSION:-0.7.2}"
if docker info 2>/dev/null | grep -q "sysbox-runc"; then
  INSTALLED_SYSBOX="$(sysbox-runc --version 2>/dev/null | awk '/version:/ {print $2; exit}')"
  if [ "$INSTALLED_SYSBOX" = "$SYSBOX_VERSION" ]; then
    echo "  [PASS] Sysbox runtime ${INSTALLED_SYSBOX} (workflow execution)"
  else
    echo "  [WARN] Sysbox runtime ${INSTALLED_SYSBOX:-unknown} is registered; expected ${SYSBOX_VERSION}"
    echo "         Reinstall with: sudo ./scripts/setup-sysbox.sh"
  fi
  # Workflow containers run with a read-only rootfs. Without this flag Sysbox
  # refuses to let the inner Docker daemon create its cgroup, so every Nextflow
  # execution fails at container start.
  if ps -o args= -C sysbox-mgr 2>/dev/null | grep -q -- "--relaxed-read-only"; then
    echo "  [PASS] sysbox-mgr --relaxed-read-only (read-only workflow rootfs)"
  else
    echo "  [FAIL] sysbox-mgr is missing --relaxed-read-only"
    echo "         Workflow executions will fail: the inner daemon cannot create"
    echo "         its cgroup on a read-only rootfs."
    echo "         Fix with: sudo ./scripts/setup-sysbox.sh"
    ERRORS=$((ERRORS + 1))
  fi
else
  echo "  [WARN] Sysbox runtime not registered — the Nextflow execution class cannot run"
  echo "         Install with: sudo ./scripts/setup-sysbox.sh"
fi

# Check foreign-architecture emulation. It is enabled by default; a host can
# opt out when it only wants native images.
EMULATION_ENABLED="${EXECUTION_EMULATION_ENABLED:-true}"
if [ -z "${EXECUTION_EMULATION_ENABLED:-}" ] && [ -f "$FERRY_HOME/.env" ]; then
  ENV_EMULATION="$(sed -n 's/^EXECUTION_EMULATION_ENABLED=//p' "$FERRY_HOME/.env" | tail -1)"
  [ -n "$ENV_EMULATION" ] && EMULATION_ENABLED="$ENV_EMULATION"
fi
if [ "$(printf '%s' "$EMULATION_ENABLED" | tr '[:upper:]' '[:lower:]')" != "false" ]; then
  KERNEL_BASE="$(uname -r | cut -d- -f1)"
  if [ "$(printf '%s\n%s\n' "$KERNEL_BASE" "6.7" | sort -V | head -1)" != "6.7" ]; then
    echo "  [FAIL] Emulation: kernel $(uname -r) lacks Sysbox binfmt namespacing (needs 6.7+)"
    ERRORS=$((ERRORS + 1))
  elif [ -e /proc/sys/fs/binfmt_misc/qemu-x86_64 ] &&
       [ -e /usr/bin/qemu-x86_64-static ] &&
       [ -e /usr/lib/binfmt.d/qemu-x86_64.conf ]; then
    echo "  [PASS] Emulation: QEMU x86_64 registered"
  else
    echo "  [FAIL] Emulation enabled but QEMU x86_64 is not provisioned"
    echo "         Run: sudo ./scripts/setup-emulation.sh"
    ERRORS=$((ERRORS + 1))
  fi
fi

# Check execution-store headroom. The API reports the same floor as degraded,
# and the worker refuses to start new work below it.
MIN_FREE_DISK_GB="${MIN_FREE_DISK_GB:-5}"
if [ -f "$FERRY_HOME/.env" ]; then
  ENV_MIN="$(sed -n 's/^MIN_FREE_DISK_GB=//p' "$FERRY_HOME/.env" | tail -1)"
  [ -n "$ENV_MIN" ] && MIN_FREE_DISK_GB="$ENV_MIN"
fi
OUTPUT_DIR="${OUTPUT_DIR:-/var/lib/ferry/outputs}"
if [ -d "$OUTPUT_DIR" ]; then
  AVAILABLE_KB="$(df -Pk "$OUTPUT_DIR" | awk 'NR==2 {print $4}')"
  AVAILABLE_GB=$((AVAILABLE_KB / 1024 / 1024))
  if [ "$AVAILABLE_GB" -ge "$MIN_FREE_DISK_GB" ]; then
    echo "  [PASS] Execution storage: ${AVAILABLE_GB} GiB free (minimum ${MIN_FREE_DISK_GB} GiB)"
  else
    echo "  [FAIL] Execution storage: ${AVAILABLE_GB} GiB free, below minimum ${MIN_FREE_DISK_GB} GiB"
    ERRORS=$((ERRORS + 1))
  fi
else
  echo "  [WARN] Execution storage path not found: $OUTPUT_DIR"
fi

# Check the host scratch provisioner when scratch quotas are enabled.
SCRATCH_ENABLED="true"
if [ -f "$FERRY_HOME/.env" ]; then
  ENV_SCRATCH="$(sed -n 's/^EXECUTION_SCRATCH_ENABLED=//p' "$FERRY_HOME/.env" | tail -1)"
  [ -n "$ENV_SCRATCH" ] && SCRATCH_ENABLED="$ENV_SCRATCH"
fi
if [ "$(printf '%s' "$SCRATCH_ENABLED" | tr '[:upper:]' '[:lower:]')" != "false" ]; then
  if systemctl is-active --quiet ferry-storage && [ -S /run/ferry/storage.sock ]; then
    echo "  [PASS] Scratch provisioner"
  else
    echo "  [FAIL] Scratch provisioner is not active or its socket is missing"
    echo "         Run: sudo ./scripts/setup-storage.sh"
    ERRORS=$((ERRORS + 1))
  fi
fi

# Check compose file exists
if [ -f "$COMPOSE_FILE" ]; then
  echo "  [PASS] docker-compose.yml found"
else
  echo "  [FAIL] docker-compose.yml not found"
  ERRORS=$((ERRORS + 1))
fi

# Check each service container
for SERVICE in reverse-proxy frontend backend postgres redis worker; do
  STATUS=$(docker compose -f "$COMPOSE_FILE" ps --format json "$SERVICE" 2>/dev/null | grep -c '"State":"running"' || true)
  if [ "$STATUS" -ge 1 ]; then
    echo "  [PASS] $SERVICE"
  else
    echo "  [FAIL] $SERVICE"
    ERRORS=$((ERRORS + 1))
  fi
done

# Resolve the reachable URL: explicit env var > execution context > .env > default
if [ -z "${PUBLIC_URL:-}" ] && [ -f .ferry-context ]; then
  PUBLIC_URL="$(sed -n 's/^FERRY_REACHABLE_URL=//p' .ferry-context 2>/dev/null || true)"
fi
if [ -z "${PUBLIC_URL:-}" ] && [ -f .env ]; then
  PUBLIC_URL="$(sed -n 's/^PUBLIC_URL=//p' .env 2>/dev/null || true)"
fi
DEFAULT_URL="${PUBLIC_URL:-https://localhost}"

# Check API health endpoint through reverse proxy
API_URL="${API_URL:-$DEFAULT_URL}"
if curl -skf --connect-timeout 5 "${API_URL}/api/health" >/dev/null 2>&1; then
  echo "  [PASS] API health endpoint"
else
  echo "  [FAIL] API health endpoint"
  ERRORS=$((ERRORS + 1))
fi

# Check frontend is serving through reverse proxy
FRONTEND_URL="${FRONTEND_URL:-$DEFAULT_URL}"
if curl -skf --connect-timeout 5 "${FRONTEND_URL}/" >/dev/null 2>&1; then
  echo "  [PASS] Frontend"
else
  echo "  [FAIL] Frontend"
  ERRORS=$((ERRORS + 1))
fi

echo ""
if [ "$ERRORS" -eq 0 ]; then
  echo "=== All checks passed ==="
  exit 0
else
  echo "=== ${ERRORS} check(s) failed ==="
  exit 1
fi
