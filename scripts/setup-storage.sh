#!/usr/bin/env bash
set -euo pipefail

# setup-storage.sh — provision the quota-enabled execution scratch filesystem.
#
# Runs on the platform host as root. Creates a loopback XFS filesystem (or uses
# an existing mount), starts the host scratch provisioner, and leaves it ready
# for the worker. Idempotent.
#
# Production may replace the loopback file with a dedicated XFS volume; the
# service and quota model are unchanged.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SCRATCH_ROOT="${SCRATCH_ROOT:-/var/lib/ferry/scratch}"
SCRATCH_IMAGE="${SCRATCH_IMAGE:-/var/lib/ferry/scratch.img}"
SCRATCH_GB="${FERRY_SCRATCH_DISK_GB:-8}"
STORAGE_MAX_MB="${MAX_EXECUTION_DISK_MB:-6144}"
STORAGE_MIN_FREE_MB="${MIN_FREE_DISK_GB:-5}000"
SOCKET_DIR="${SCRATCH_SOCKET_DIR:-/run/ferry}"
SOCKET_PATH="${SCRATCH_SOCKET:-${SOCKET_DIR}/storage.sock}"
SERVICE_NAME="ferry-storage"

if [ -f "${REPO_ROOT}/.env" ]; then
  ENV_ENABLED="$(sed -n 's/^EXECUTION_SCRATCH_ENABLED=//p' "${REPO_ROOT}/.env" | tail -1)"
  if [ "${ENV_ENABLED,,}" = "false" ]; then
    echo "  Execution scratch is disabled (EXECUTION_SCRATCH_ENABLED=false); skipping."
    exit 0
  fi
  ENV_SCRATCH_GB="$(sed -n 's/^FERRY_SCRATCH_DISK_GB=//p' "${REPO_ROOT}/.env" | tail -1)"
  ENV_MAX_MB="$(sed -n 's/^MAX_EXECUTION_DISK_MB=//p' "${REPO_ROOT}/.env" | tail -1)"
  [ -n "${ENV_SCRATCH_GB}" ] && SCRATCH_GB="${ENV_SCRATCH_GB}"
  [ -n "${ENV_MAX_MB}" ] && STORAGE_MAX_MB="${ENV_MAX_MB}"
fi

if [ "$(id -u)" -ne 0 ]; then
  echo "ERROR: setup-storage.sh must run as root" >&2
  exit 1
fi

log() { echo "  $*"; }

if ! command -v mkfs.xfs >/dev/null 2>&1 || ! command -v xfs_quota >/dev/null 2>&1; then
  log "Installing xfsprogs"
  DEBIAN_FRONTEND=noninteractive apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq xfsprogs >/dev/null
fi

mkdir -p "${SCRATCH_ROOT}" "${SOCKET_DIR}"

if ! mountpoint -q "${SCRATCH_ROOT}"; then
  if [ ! -f "${SCRATCH_IMAGE}" ]; then
    log "Creating ${SCRATCH_GB} GiB scratch image ${SCRATCH_IMAGE}"
    fallocate -l "${SCRATCH_GB}G" "${SCRATCH_IMAGE}"
    mkfs.xfs -f "${SCRATCH_IMAGE}" >/dev/null
  fi

  if ! grep -qE "^[[:space:]]*${SCRATCH_IMAGE}[[:space:]]+${SCRATCH_ROOT}[[:space:]]+xfs" /etc/fstab; then
    echo "${SCRATCH_IMAGE} ${SCRATCH_ROOT} xfs loop,prjquota,nofail 0 0" >> /etc/fstab
  fi
  log "Mounting scratch filesystem"
  mount "${SCRATCH_ROOT}"
fi

if ! findmnt -n -o OPTIONS "${SCRATCH_ROOT}" | grep -qw prjquota; then
  echo "ERROR: ${SCRATCH_ROOT} is not mounted with prjquota" >&2
  exit 1
fi

chown root:docker "${SOCKET_DIR}"
chmod 0750 "${SOCKET_DIR}"

INSTALL_DIR="/usr/local/lib/ferry"
ENV_FILE="/etc/ferry-storage.env"
install -d -m 0755 -o root -g root "${INSTALL_DIR}"
install -m 0755 -o root -g root "${REPO_ROOT}/scripts/ferry-storage-provisioner.py" "${INSTALL_DIR}/ferry-storage-provisioner.py"
if [ "$(stat -c '%U' "${INSTALL_DIR}/ferry-storage-provisioner.py")" != "root" ] || [ -n "$(find "${INSTALL_DIR}/ferry-storage-provisioner.py" -perm /022 -print -quit)" ]; then
  echo "ERROR: installed provisioner is not root-owned and non-writable" >&2
  exit 1
fi
cat > "${ENV_FILE}" <<EOF
FERRY_STORAGE_MAX_MB=${STORAGE_MAX_MB}
FERRY_STORAGE_MIN_FREE_MB=${STORAGE_MIN_FREE_MB}
EOF
chown root:root "${ENV_FILE}"
chmod 0644 "${ENV_FILE}"

UNIT_PATH="/etc/systemd/system/${SERVICE_NAME}.service"
cat > "${UNIT_PATH}" <<EOF
[Unit]
Description=FERRY execution scratch provisioner
After=local-fs.target
Before=docker.service

[Service]
Type=simple
User=root
Group=root
EnvironmentFile=${ENV_FILE}
ExecStart=/usr/bin/python3 ${INSTALL_DIR}/ferry-storage-provisioner.py --root ${SCRATCH_ROOT} --socket ${SOCKET_PATH}
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "${SERVICE_NAME}" >/dev/null
systemctl restart "${SERVICE_NAME}"
sleep 1
if ! systemctl is-active --quiet "${SERVICE_NAME}"; then
  echo "ERROR: ${SERVICE_NAME} failed to start" >&2
  journalctl -u "${SERVICE_NAME}" --no-pager -n 30 >&2 || true
  exit 1
fi

if [ ! -S "${SOCKET_PATH}" ]; then
  echo "ERROR: scratch provisioner socket not created: ${SOCKET_PATH}" >&2
  exit 1
fi

log "Scratch filesystem ready at ${SCRATCH_ROOT} (max ${STORAGE_MAX_MB} MB per job)"
log "Provisioner listening at ${SOCKET_PATH}"
