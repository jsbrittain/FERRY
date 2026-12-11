#!/usr/bin/env bash
set -euo pipefail

FERRY_HOME="${FERRY_HOME:-/opt/ferry}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/ferry}"
COMPOSE_FILE="${FERRY_HOME}/docker-compose.yml"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)

# Encryption credentials live outside both the archive and the backup
# directory. The archive contains .env (and therefore SECRET_KEY), so a key
# stored alongside the archive would not protect it. The default location is
# the operator's home, which is neither part of the backup nor on the data
# volume.
CREDENTIAL_DIR="${FERRY_BACKUP_CREDENTIAL_DIR:-${HOME:-/root}/.config/ferry}"
AGE_KEY_FILE="${BACKUP_KEY_FILE:-${CREDENTIAL_DIR}/backup.agekey}"

# Archives are institutional state: keep them private to the orchestrating user.
umask 077

STAGE=""
ARCHIVE=""
KEY_CREATED=false

cleanup() {
  local status=$?
  if [ -n "$STAGE" ] && [ -d "$STAGE" ]; then
    rm -rf "$STAGE"
  fi
  # Never leave a partial archive behind: an incomplete backup that looks
  # usable is worse than no backup at all.
  if [ "$status" -ne 0 ] && [ -n "$ARCHIVE" ] && [ -f "$ARCHIVE" ]; then
    rm -f "$ARCHIVE"
  fi
  return 0
}
trap cleanup EXIT

die() {
  echo "Error: $*" >&2
  exit 1
}

echo "=== FERRY Backup ==="

# ── Encryption method ────────────────────────────────────────────────────────
# age is required. It is a purpose-built file encryption tool whose output is
# authenticated; the previous openssl fallback used unauthenticated CBC, so it
# is no longer accepted for new archives. Existing openssl archives can still
# be verified and restored by restore.sh, which warns when it meets one.
if [ -n "${BACKUP_ENCRYPTION:-}" ] && [ "$BACKUP_ENCRYPTION" != "age" ]; then
  die "BACKUP_ENCRYPTION must be 'age'; unauthenticated backups are not supported."
fi
command -v age >/dev/null 2>&1 \
  || die "'age' is required (install the 'age' package). Unauthenticated backups are not supported."
command -v age-keygen >/dev/null 2>&1 \
  || die "'age-keygen' is required (install the 'age' package)."
ENCRYPTION=age

_ensure_credential_dir() {
  mkdir -p "$CREDENTIAL_DIR"
  chmod 700 "$CREDENTIAL_DIR"
}

_ensure_age_identity() {
  _ensure_credential_dir
  if [ ! -f "$AGE_KEY_FILE" ]; then
    (umask 077; age-keygen -o "$AGE_KEY_FILE" >/dev/null 2>&1)
    chmod 600 "$AGE_KEY_FILE"
    KEY_CREATED=true
  fi
  AGE_RECIPIENT=$(sed -n 's/^# public key: //p' "$AGE_KEY_FILE")
  [ -n "$AGE_RECIPIENT" ] || die "could not read a public key from $AGE_KEY_FILE."
}

_ensure_age_identity
ARCHIVE="${BACKUP_DIR}/ferry_${TIMESTAMP}.tar.gz.age"

mkdir -p "$BACKUP_DIR"

# ── Collect state ────────────────────────────────────────────────────────────
# Staging holds plaintext briefly (the .env copy and the SQL dump). It is
# created mode 0700 outside the backup directory and removed on exit, so no
# plaintext survives the run and none is ever written next to the archives.
STAGE=$(mktemp -d "${TMPDIR:-/tmp}/ferry-backup.XXXXXX")
chmod 700 "$STAGE"

echo "Backing up PostgreSQL..."
docker compose -f "$COMPOSE_FILE" exec -T postgres pg_dumpall -U ferry > "${STAGE}/postgres.sql"

echo "Backing up configuration..."
if [ -f "${FERRY_HOME}/.env" ]; then
  cp "${FERRY_HOME}/.env" "${STAGE}/.env"
  chmod 600 "${STAGE}/.env"
fi

echo "Backing up data volumes..."
if [ -d "/var/lib/ferry" ]; then
  # Execution scratch is disposable and large (a loopback image plus the
  # filesystem it backs), and institutional data is mounted here but owned by
  # the institution. Neither belongs in the archive.
  data_rc=0
  tar czf "${STAGE}/data.tar.gz" -C /var/lib/ferry \
    --exclude='./scratch' \
    --exclude='./scratch.img' \
    --exclude='./data' \
    . || data_rc=$?
  # Exit 1 means "some files changed while being read" — a live output being
  # written, for example. The archive is still usable; anything above that is a
  # real failure.
  if [ "$data_rc" -eq 1 ]; then
    echo "WARNING: some files changed while being archived; the affected copies"
    echo "         may be incomplete. The database dump is unaffected."
  elif [ "$data_rc" -ne 0 ]; then
    die "tar failed while archiving /var/lib/ferry (exit ${data_rc})."
  fi
fi

# ── Encrypt ──────────────────────────────────────────────────────────────────
echo "Encrypting archive (${ENCRYPTION})..."
tar czf - -C "$STAGE" . | age --encrypt --recipient "$AGE_RECIPIENT" --output "$ARCHIVE"

# Assert the archive is genuinely encrypted. '1f 8b' is a gzip header, which is
# what an unencrypted archive would start with.
if [ "$(head -c 2 "$ARCHIVE" | od -An -tx1 | tr -d ' \n')" = "1f8b" ]; then
  die "archive ${ARCHIVE} is not encrypted; refusing to keep it."
fi

chmod 600 "$ARCHIVE"

# ── Retention ────────────────────────────────────────────────────────────────
echo "Cleaning up old backups..."
find "$BACKUP_DIR" -maxdepth 1 -type f \
  \( -name 'ferry_*.tar.gz.age' -o -name 'ferry_*.tar.gz.enc' -o -name 'ferry_*.tar.gz' \) \
  -mtime +30 -delete

# ── Report ───────────────────────────────────────────────────────────────────
if [ "$KEY_CREATED" = true ]; then
  echo ""
  echo "A new backup key was generated:"
  echo "  Identity:  ${AGE_KEY_FILE}"
  echo "  Recipient: ${AGE_RECIPIENT}"
  echo ""
  echo "Store this key separately from the backups. Without it, no archive"
  echo "produced by this installation can be restored."
  echo ""
fi

echo ""
echo "=== Backup complete: ${ARCHIVE} ==="
echo "Encrypted with: ${ENCRYPTION}"
echo "Size: $(du -h "$ARCHIVE" | cut -f1)"
echo ""
echo "Transfer this archive off the VM and keep the key elsewhere."
