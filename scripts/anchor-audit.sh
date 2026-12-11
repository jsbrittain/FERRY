#!/usr/bin/env bash
set -euo pipefail

# anchor-audit.sh — write a signed checkpoint of the audit ledger head
#
# The ledger's hash chain detects edits only while the database is trusted to
# report its own contents. An anchor signed with a key held outside the
# database (and outside the database host, ideally) makes a wholesale rewrite
# detectable: the rewritten chain cannot reproduce the anchored hash.
#
# The anchor file and its detached signature are written to
# FERRY_AUDIT_ANCHOR_DIR (default ~/.config/ferry/audit-anchors). The signing
# key is generated on first use in FERRY_AUDIT_ANCHOR_KEY (default
# ~/.config/ferry/audit-anchor-key.pem). Point the anchor directory at
# off-host or write-once storage to get the full benefit.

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

command -v openssl >/dev/null 2>&1 || die "openssl is required to sign the anchor."
command -v python3 >/dev/null 2>&1 || die "python3 is required to write the anchor."

umask 077
mkdir -p "$ANCHOR_DIR"
chmod 700 "$ANCHOR_DIR"

if [ ! -f "$KEY_FILE" ]; then
  openssl ecparam -name prime256v1 -genkey -noout -out "$KEY_FILE"
  chmod 600 "$KEY_FILE"
  openssl ec -in "$KEY_FILE" -pubout -out "$PUB_FILE" >/dev/null 2>&1
  chmod 600 "$PUB_FILE"
  echo "Generated audit anchor key: $KEY_FILE"
  echo "Store the private key separately from the anchors and the database."
fi

[ -f "$PUB_FILE" ] || die "public key not found at $PUB_FILE"

echo "=== FERRY audit anchor ==="
head_json="$(
  cd "$FERRY_HOME" &&
    docker compose --env-file ./.env --env-file ./.ferry-compose.env \
      -f "$COMPOSE_FILE" exec -T backend python -m app.cli audit-head
)"
sequence="$(printf '%s' "$head_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["sequence"])')"
event_hash="$(printf '%s' "$head_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["event_hash"])')"
occurred_at="$(printf '%s' "$head_json" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("occurred_at") or "")')"

if [ "$sequence" = "0" ]; then
  echo "Audit ledger is empty; nothing to anchor."
  exit 0
fi

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
anchor="${ANCHOR_DIR}/anchor-${timestamp}.json"

python3 - "$anchor" "$sequence" "$event_hash" "$occurred_at" <<'PY'
import json
import sys
from datetime import datetime, timezone

path, sequence, event_hash, occurred_at = sys.argv[1:]
payload = {
    "sequence": int(sequence),
    "event_hash": event_hash,
    "occurred_at": occurred_at or None,
    "anchored_at": datetime.now(timezone.utc).isoformat(),
}
with open(path, "w", encoding="utf-8") as handle:
    json.dump(payload, handle, indent=2, sort_keys=True)
    handle.write("\n")
PY

openssl dgst -sha256 -sign "$KEY_FILE" -out "${anchor}.sig" "$anchor"
chmod 600 "$anchor" "${anchor}.sig"

# Keep a year of daily anchors; older ones can be archived by the operator.
find "$ANCHOR_DIR" -maxdepth 1 -name 'anchor-*.json' -mtime +365 -print0 |
  while IFS= read -r -d '' old; do
    rm -f "$old" "${old}.sig"
  done

echo "Anchored sequence ${sequence}: ${anchor}"
echo "Signature: ${anchor}.sig"
