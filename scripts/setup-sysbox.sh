#!/usr/bin/env bash
set -euo pipefail

# setup-sysbox.sh — provision the Sysbox container runtime
#
# Sysbox is the runtime used by the workflow execution class (Nextflow): it
# gives the job container a user namespace and a virtualised /proc, so Nextflow
# can run its own Docker daemon and spawn task containers without a host socket
# or privileged mode.
#
# Runs on the platform host (the VM or machine running Docker), never inside a
# container. Requires root and systemd.
#
# Guest provisioning installs Sysbox from vm/cloud-init.yaml. This script is the
# fallback for remote hosts, upgrades and bootstrap. Keep the pinned version and
# checksums in sync with that file.
#
# Idempotent: does nothing when the pinned version is already installed.
#
# Run this before `docker compose up`: the Sysbox installer may restart Docker.

SYSBOX_VERSION="${SYSBOX_VERSION:-0.7.2}"

# Published checksums for the pinned release (GitHub release assets).
declare -A SYSBOX_SHA256=(
  [amd64]="50cde0e1124c2f028792ca66ab6b3949730ec38768dca1ef93d669802275ddd9"
  [arm64]="b565c1ae4fbd4df4892e771edf121e4308db5b4699402b45768d00cda52ea2e9"
)

log() { echo "  $*"; }

if [ "$(id -u)" -ne 0 ]; then
  echo "ERROR: setup-sysbox.sh must run as root (it installs packages and" >&2
  echo "       manages the Docker daemon). Try: sudo $0" >&2
  exit 1
fi

# Workflow-class containers run with a read-only root filesystem. Sysbox's
# inner Docker daemon still has to create its cgroup, which Sysbox refuses on a
# read-only rootfs unless sysbox-mgr is started with --relaxed-read-only. That
# flag re-enables writes to the kernel-owned paths Sysbox manages (cgroup,
# binfmt) without relaxing the container's own filesystem: a write to /opt
# still fails with EROFS.
SYSBOX_MGR_DROPIN="/etc/systemd/system/sysbox-mgr.service.d/relaxed-read-only.conf"

configure_relaxed_read_only() {
  if ps -o args= -C sysbox-mgr 2>/dev/null | grep -q -- "--relaxed-read-only"; then
    log "sysbox-mgr already runs with --relaxed-read-only"
    return 0
  fi

  log "Enabling --relaxed-read-only for sysbox-mgr (read-only workflow rootfs)"
  mkdir -p "$(dirname "$SYSBOX_MGR_DROPIN")"
  cat > "$SYSBOX_MGR_DROPIN" <<'EOF'
[Service]
# Restart with the flag if the distribution package changes ExecStart.
ExecStart=
ExecStart=/usr/bin/sysbox-mgr --relaxed-read-only
EOF
  systemctl daemon-reload
  # Restarting sysbox-mgr disrupts running sysbox containers; this only happens
  # once, on install or upgrade.
  systemctl restart sysbox-mgr

  for _ in $(seq 1 15); do
    if ps -o args= -C sysbox-mgr 2>/dev/null | grep -q -- "--relaxed-read-only"; then
      log "sysbox-mgr restarted with --relaxed-read-only"
      return 0
    fi
    sleep 1
  done

  echo "ERROR: sysbox-mgr did not start with --relaxed-read-only." >&2
  echo "       Read-only workflow containers will fail to start their inner" >&2
  echo "       Docker daemon. Check: systemctl status sysbox-mgr" >&2
  exit 1
}

case "$(uname -m)" in
  x86_64 | amd64) ARCH=amd64 ;;
  aarch64 | arm64) ARCH=arm64 ;;
  *)
    echo "ERROR: Sysbox has no package for architecture $(uname -m)" >&2
    exit 1
    ;;
esac

EXPECTED_SHA="${SYSBOX_SHA256[$ARCH]:-}"
if [ -z "$EXPECTED_SHA" ]; then
  echo "ERROR: no pinned checksum for architecture $ARCH" >&2
  exit 1
fi

# Already installed at the pinned version: make sure Docker still knows about it
# (a Docker upgrade can drop the runtime entry) and stop.
if command -v sysbox-runc >/dev/null 2>&1; then
  INSTALLED="$(sysbox-runc --version 2>/dev/null | awk '/version:/ {print $2; exit}')"
  if [ "$INSTALLED" = "$SYSBOX_VERSION" ]; then
    log "Sysbox $INSTALLED already installed"
    if ! docker info 2>/dev/null | grep -q "sysbox-runc"; then
      log "Docker does not list sysbox-runc; reloading Docker"
      systemctl reload docker 2>/dev/null || systemctl restart docker
    fi
    if ! docker info 2>/dev/null | grep -q "sysbox-runc"; then
      echo "ERROR: Sysbox is installed but Docker does not list the runtime." >&2
      exit 1
    fi
    configure_relaxed_read_only
    exit 0
  fi
  log "Sysbox $INSTALLED installed; replacing with $SYSBOX_VERSION"
fi

if ! command -v jq >/dev/null 2>&1; then
  log "Installing jq (required by the Sysbox installer)"
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq jq >/dev/null
fi

WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

DEB="${WORK_DIR}/sysbox-ce_${SYSBOX_VERSION}.linux_${ARCH}.deb"
URL="https://github.com/nestybox/sysbox/releases/download/v${SYSBOX_VERSION}/sysbox-ce_${SYSBOX_VERSION}.linux_${ARCH}.deb"

log "Downloading Sysbox ${SYSBOX_VERSION} (${ARCH})"
if ! curl -fsSL "$URL" -o "$DEB"; then
  echo "ERROR: could not download $URL" >&2
  echo "       A GitHub release asset is required; without network access," >&2
  echo "       install the package manually and re-run this script." >&2
  exit 1
fi

ACTUAL_SHA="$(sha256sum "$DEB" | awk '{print $1}')"
if [ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]; then
  echo "ERROR: checksum mismatch for Sysbox ${SYSBOX_VERSION} (${ARCH})" >&2
  echo "  expected: $EXPECTED_SHA" >&2
  echo "  actual:   $ACTUAL_SHA" >&2
  exit 1
fi

# The installer configures Docker (adding the runtime, and network ranges if
# absent) and may restart the daemon. That is why this runs before compose.
log "Installing Sysbox ${SYSBOX_VERSION} (Docker may restart)"
DEBIAN_FRONTEND=noninteractive apt-get install -y "$DEB" >/dev/null

if ! systemctl is-active --quiet sysbox; then
  systemctl start sysbox
fi

if ! docker info 2>/dev/null | grep -q "sysbox-runc"; then
  # Older Docker versions pick up the runtime only after a reload; some need a
  # restart. A reload is preferred because it does not stop containers.
  systemctl reload docker 2>/dev/null || systemctl restart docker
  sleep 2
fi

if ! docker info 2>/dev/null | grep -q "sysbox-runc"; then
  echo "ERROR: Sysbox installed but Docker does not list the runtime." >&2
  echo "       Restart Docker and re-run: systemctl restart docker" >&2
  exit 1
fi

configure_relaxed_read_only

log "Sysbox ${SYSBOX_VERSION} installed and registered with Docker"
