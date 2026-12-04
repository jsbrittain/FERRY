#!/usr/bin/env bash
set -euo pipefail

# setup-emulation.sh — provision foreign-architecture emulation
#
# FERRY's default policy is to accept foreign-architecture images and run them
# under QEMU. This script installs the guest/host-side assets used by both:
#
#   * host Docker, for standard execution and for the outer image tooling;
#   * Sysbox containers, which bind these files into a privileged inner helper
#     that registers a private binfmt namespace.
#
# It is intentionally separate from setup-sysbox.sh: emulation is a host policy
# decision, and a host may opt out with EXECUTION_EMULATION_ENABLED=false.

log() { echo "  $*"; }

if [ "$(id -u)" -ne 0 ]; then
  echo "ERROR: setup-emulation.sh must run as root (it installs packages)." >&2
  echo "       Try: sudo $0" >&2
  exit 1
fi

if [ "$(uname -s)" != "Linux" ]; then
  echo "ERROR: emulation provisioning requires a Linux execution host/guest." >&2
  exit 1
fi

KERNEL_RELEASE="$(uname -r)"
KERNEL_BASE="${KERNEL_RELEASE%%-*}"
if [ "$(printf '%s\n%s\n' "$KERNEL_BASE" "6.7" | sort -V | head -1)" != "6.7" ]; then
  echo "ERROR: kernel ${KERNEL_RELEASE} is too old for Sysbox binfmt namespacing." >&2
  echo "       FERRY requires Linux 6.7 or later for emulation inside the" >&2
  echo "       workflow execution class." >&2
  exit 1
fi

if ! command -v apt-get >/dev/null 2>&1; then
  echo "ERROR: automatic emulation provisioning currently supports Debian/Ubuntu" >&2
  echo "       hosts. Install qemu-user-static and binfmt-support for this host." >&2
  exit 1
fi

log "Installing QEMU user-mode emulation (kernel ${KERNEL_RELEASE})"
DEBIAN_FRONTEND=noninteractive apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
  qemu-user-static binfmt-support >/dev/null

# Ubuntu/debconf registers the handler during package installation. Explicitly
# enable it for hosts where the package was already installed but the handler
# is missing.
if command -v update-binfmts >/dev/null 2>&1; then
  update-binfmts --enable qemu-x86_64 >/dev/null 2>&1 || true
fi
if command -v systemctl >/dev/null 2>&1; then
  systemctl start systemd-binfmt >/dev/null 2>&1 || true
fi

for asset in \
  /usr/bin/qemu-x86_64-static \
  /usr/libexec/qemu-binfmt/x86_64-binfmt-P \
  /usr/lib/binfmt.d/qemu-x86_64.conf
do
  if [ ! -e "$asset" ]; then
    echo "ERROR: expected QEMU asset is missing after installation: $asset" >&2
    exit 1
  fi
done

if [ ! -e /proc/sys/fs/binfmt_misc/qemu-x86_64 ]; then
  echo "ERROR: qemu-x86_64 is not registered with the host binfmt_misc." >&2
  echo "       Check: systemctl status systemd-binfmt" >&2
  exit 1
fi

log "QEMU x86_64 emulation installed and registered"
