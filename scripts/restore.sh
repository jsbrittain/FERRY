#!/usr/bin/env bash
set -euo pipefail

FERRY_HOME="${FERRY_HOME:-/opt/ferry}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/ferry}"
COMPOSE_FILE="${FERRY_HOME}/docker-compose.yml"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$FERRY_HOME"

# Docker Compose needs the materialised runtime environment, not just .env:
# PUBLIC_URL_HOST (derived from the execution context) is what Caddy uses to
# find its certificate. Bootstrap does this too; omitting it here made the
# reverse proxy fall back to "localhost" and refuse to start after an upgrade.
"$SCRIPT_DIR/prepare-env.sh" 2>/dev/null || true
COMPOSE=(docker compose --env-file ./.env --env-file ./.ferry-compose.env -f "$COMPOSE_FILE")

# Must match scripts/backup.sh: the key is never stored with the archive.
CREDENTIAL_DIR="${FERRY_BACKUP_CREDENTIAL_DIR:-${HOME:-/root}/.config/ferry}"
AGE_KEY_FILE="${BACKUP_KEY_FILE:-${CREDENTIAL_DIR}/backup.agekey}"
PASSPHRASE_FILE="${BACKUP_PASSPHRASE_FILE:-${CREDENTIAL_DIR}/backup.passphrase}"

# Parse flags
CONFIRMED=false
# --verify decrypts and inspects an archive without changing platform state.
# It answers the question that matters before an incident: can this archive be
# read, and is the key in hand the one it was written with?
VERIFY_ONLY=false
while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y)
      CONFIRMED=true
      shift
      ;;
    --verify)
      VERIFY_ONLY=true
      shift
      ;;
    --)
      shift
      break
      ;;
    -*)
      echo "Usage: $0 [--yes|-y] [--verify] <backup-file>"
      echo "Example: $0 /var/backups/ferry/ferry_20250101_120000.tar.gz.enc"
      exit 1
      ;;
    *)
      break
      ;;
  esac
done

if [ $# -ne 1 ]; then
  echo "Usage: $0 [--yes|-y] [--verify] <backup-file>"
  echo "Example: $0 /var/backups/ferry/ferry_20250101_120000.tar.gz.enc"
  exit 1
fi

BACKUP_FILE="$1"

if [ ! -f "$BACKUP_FILE" ]; then
  echo "Error: backup file not found: $BACKUP_FILE"
  exit 1
fi

die() {
  echo "Error: $*" >&2
  exit 1
}

# Identify the archive from its content rather than its name, so renamed
# archives and legacy plaintext backups still restore.
_archive_kind() {
  local header
  header=$(LC_ALL=C head -c 16 "$1" | tr -d '\0')
  case "$header" in
    age-encryption*) echo age ;;
    Salted__*) echo openssl ;;
    *)
      if [ "$(head -c 2 "$1" | od -An -tx1 | tr -d ' \n')" = "1f8b" ]; then
        echo plain
      else
        echo unknown
      fi
      ;;
  esac
}

KIND=$(_archive_kind "$BACKUP_FILE")

echo "=== FERRY Restore ==="
echo "Backup:  $BACKUP_FILE"
echo "Archive: ${KIND}"

case "$KIND" in
  age)
    command -v age >/dev/null 2>&1 || die "'age' is required to decrypt this archive."
    [ -f "$AGE_KEY_FILE" ] \
      || die "backup key not found at ${AGE_KEY_FILE}. Copy the identity used when the backup was created, or set BACKUP_KEY_FILE."
    ;;
  openssl)
    command -v openssl >/dev/null 2>&1 || die "'openssl' is required to decrypt this archive."
    [ -f "$PASSPHRASE_FILE" ] \
      || die "backup passphrase not found at ${PASSPHRASE_FILE}. Copy the passphrase file used when the backup was created, or set BACKUP_PASSPHRASE_FILE."
    echo "WARNING: this archive uses the removed openssl fallback; it is not authenticated." >&2
    ;;
  plain)
    echo ""
    echo "WARNING: this archive is not encrypted."
    echo "Archives produced by current releases are encrypted; this one predates"
    echo "that change (or was created with an older script). It will restore, but"
    echo "treat its contents as exposed."
    ;;
  *)
    die "unrecognised archive format: ${BACKUP_FILE}"
    ;;
esac

# Require explicit confirmation before destructive operations
if [ "$VERIFY_ONLY" = false ] && [ "$CONFIRMED" = false ]; then
  echo ""
  echo "WARNING: This will DESTROY all current data and replace it"
  echo "with the state from the backup archive."
  echo ""
  echo "  - All services will be stopped"
  echo "  - The database will be overwritten"
  echo "  - All current platform state will be lost"
  echo ""
  read -p "Continue? [y/N] " confirm
  if [ "$confirm" != "y" ] && [ "$confirm" != "Y" ]; then
    echo "Restore cancelled."
    exit 1
  fi
fi

# Extract backup. Decryption streams into tar so no decrypted copy of the
# archive is written to disk.
RESTORE_DIR=$(mktemp -d "${TMPDIR:-/tmp}/ferry_restore.XXXXXX")
chmod 700 "$RESTORE_DIR"
cleanup() { rm -rf "$RESTORE_DIR"; }
trap cleanup EXIT

echo "Extracting archive..."
case "$KIND" in
  age)
    decrypt() { age --decrypt --identity "$AGE_KEY_FILE" "$BACKUP_FILE"; }
    ;;
  openssl)
    decrypt() {
      openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 \
        -pass "file:${PASSPHRASE_FILE}" -in "$BACKUP_FILE"
    }
    ;;
  plain)
    decrypt() { cat "$BACKUP_FILE"; }
    ;;
esac

if ! decrypt | tar xzf - -C "$RESTORE_DIR"; then
  die "could not decrypt or unpack ${BACKUP_FILE}: the archive is damaged, or the key does not match the one used to create it."
fi

# Current archives place their contents at the archive root. Older archives
# (before the encryption change) wrapped everything in a timestamped directory.
EXTRACTED_DIR="$RESTORE_DIR"
if [ ! -f "${EXTRACTED_DIR}/postgres.sql" ]; then
  EXTRACTED_DIR=$(find "$RESTORE_DIR" -maxdepth 3 -name postgres.sql -printf '%h\n' | head -1)
fi

if [ -z "$EXTRACTED_DIR" ] || [ ! -f "${EXTRACTED_DIR}/postgres.sql" ]; then
  die "no postgres.sql found in backup"
fi

if [ "$VERIFY_ONLY" = true ]; then
  echo ""
  echo "Archive decrypts and contains a restorable payload:"
  echo "  postgres.sql   $(du -h "${EXTRACTED_DIR}/postgres.sql" | cut -f1)"
  if [ -f "${EXTRACTED_DIR}/.env" ]; then
    echo "  .env           present"
  else
    echo "  .env           MISSING — sessions and secrets will not be restored"
  fi
  if [ -f "${EXTRACTED_DIR}/data.tar.gz" ]; then
    echo "  data.tar.gz    $(du -h "${EXTRACTED_DIR}/data.tar.gz" | cut -f1), $(tar tzf "${EXTRACTED_DIR}/data.tar.gz" | wc -l) entries"
  else
    echo "  data.tar.gz    absent — no bundles, outputs or releases in this archive"
  fi
  if ! grep -q 'CREATE ROLE' "${EXTRACTED_DIR}/postgres.sql"; then
    echo ""
    echo "WARNING: postgres.sql does not look like a pg_dumpall export."
  fi
  echo ""
  echo "Verification passed. No platform state was changed."
  exit 0
fi

# Stop services
echo "Stopping services..."
"${COMPOSE[@]}" down

# Restore environment config
if [ -f "${EXTRACTED_DIR}/.env" ]; then
  echo "Restoring .env..."
  cp "${EXTRACTED_DIR}/.env" "${FERRY_HOME}/.env"
  chmod 600 "${FERRY_HOME}/.env"
fi

# Start database only for restore
echo "Starting database..."
"${COMPOSE[@]}" up -d postgres

# Wait for database
echo "Waiting for PostgreSQL..."
until "${COMPOSE[@]}" exec -T postgres pg_isready -U ferry 2>/dev/null; do
  sleep 2
done

# Restore database
echo "Restoring PostgreSQL..."
"${COMPOSE[@]}" exec -T postgres psql -U ferry < "${EXTRACTED_DIR}/postgres.sql"

# Restore data volumes
if [ -f "${EXTRACTED_DIR}/data.tar.gz" ]; then
  echo "Restoring data volumes..."
  sudo tar xzf "${EXTRACTED_DIR}/data.tar.gz" -C /var/lib/ferry
fi

# Start all services
echo "Starting all services..."
"${COMPOSE[@]}" up -d

# Run migrations
echo "Running database migrations..."
"${COMPOSE[@]}" exec -T backend alembic upgrade head

# Health check
echo "Running health checks..."
./scripts/healthcheck.sh

echo ""
echo "=== Restore complete ==="
