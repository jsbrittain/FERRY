#!/usr/bin/env bash
set -euo pipefail

# verify-audit-anchor.sh — verify the latest signed anchor and the ledger
#
# Two independent checks:
#   1. the anchor file's signature with the public key (outside the database);
#   2. the ledger's hash chain, including the anchored sequence and hash.
# A database owner who rewrites the chain cannot satisfy (1) without the
# signing key, and cannot satisfy (2) unless the rewritten chain reproduces the
# anchored hash.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FERRY_HOME="${FERRY_HOME:-$REPO_ROOT}"
COMPOSE_FILE="${FERRY_HOME}/docker-compose.yml"

ANCHOR_DIR="${FERRY_AUDIT_ANCHOR_DIR:-${HOME:-/root}/.config/ferry/audit-anchors}"
KEY_FILE="${FERRY_AUDIT_ANCHOR_KEY:-${HOME:-/root}/.config/ferry/audit-anchor-key.pem}"
PUB_FILE="${KEY_FILE%.pem}-pub.pem"

die() {
  echo "Error: $*" >&2
  exit 1
}

command -v openssl >/dev/null 2>&1 || die "openssl is required to verify the anchor."
command -v python3 >/dev/null 2>&1 || die "python3 is required to read the anchor."

if [ "$#" -gt 0 ]; then
  anchor="$1"
else
  anchor="$(find "$ANCHOR_DIR" -maxdepth 1 -name 'anchor-*.json' -print 2>/dev/null |
    sort | tail -1)"
fi
[ -n "$anchor" ] && [ -f "$anchor" ] || die "no anchor found in $ANCHOR_DIR"
[ -f "${anchor}.sig" ] || die "signature not found at ${anchor}.sig"
[ -f "$PUB_FILE" ] || die "public key not found at $PUB_FILE"

echo "=== FERRY audit anchor verification ==="
echo "Anchor: $anchor"

openssl dgst -sha256 -verify "$PUB_FILE" -signature "${anchor}.sig" "$anchor" \
  >/dev/null || die "anchor signature is invalid"
echo "Signature: valid"

sequence="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["sequence"])' "$anchor")"
event_hash="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["event_hash"])' "$anchor")"

cd "$FERRY_HOME"
docker compose --env-file ./.env --env-file ./.ferry-compose.env \
  -f "$COMPOSE_FILE" exec -T backend python -m app.cli verify-audit-chain \
  --expect-sequence "$sequence" --expect-hash "$event_hash"
