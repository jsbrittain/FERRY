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
PASSPHRASE_FILE="${BACKUP_PASSPHRASE_FILE:-${CREDENTIAL_DIR}/backup.passphrase}"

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
# age is preferred: it is a purpose-built file encryption tool with small,
# auditable key material. openssl is present on every supported host, so it is
# the guaranteed path. Backups are never written unencrypted.
ENCRYPTION="${BACKUP_ENCRYPTION:-}"
if [ -z "$ENCRYPTION" ]; then
  if command -v age >/dev/null 2>&1; then
    ENCRYPTION=age
  elif command -v openssl >/dev/null 2>&1; then
    ENCRYPTION=openssl
  else
    die "neither 'age' nor 'openssl' is available; refusing to write an unencrypted backup."
  fi
fi

case "$ENCRYPTION" in
  age)
    command -v age >/dev/null 2>&1 || die "BACKUP_ENCRYPTION=age but 'age' is not installed."
    ;;
  openssl)
    command -v openssl >/dev/null 2>&1 || die "BACKUP_ENCRYPTION=openssl but 'openssl' is not installed."
    ;;
  *)
    die "BACKUP_ENCRYPTION must be 'age' or 'openssl' (got '$ENCRYPTION'). Unencrypted backups are not supported."
    ;;
esac

_ensure_credential_dir() {
  mkdir -p "$CREDENTIAL_DIR"
  chmod 700 "$CREDENTIAL_DIR"
}

_ensure_age_identity() {
  _ensure_credential_dir
  if [ ! -f "$AGE_KEY_FILE" ]; then
    command -v age-keygen >/dev/null 2>&1 \
      || die "age-keygen is required to create $AGE_KEY_FILE (install the 'age' package)."
    (umask 077; age-keygen -o "$AGE_KEY_FILE" >/dev/null 2>&1)
    chmod 600 "$AGE_KEY_FILE"
    KEY_CREATED=true
  fi
  AGE_RECIPIENT=$(sed -n 's/^# public key: //p' "$AGE_KEY_FILE")
  [ -n "$AGE_RECIPIENT" ] || die "could not read a public key from $AGE_KEY_FILE."
}

_ensure_passphrase() {
  _ensure_credential_dir
  if [ ! -f "$PASSPHRASE_FILE" ]; then
    (umask 077; openssl rand -base64 48 > "$PASSPHRASE_FILE")
    chmod 600 "$PASSPHRASE_FILE"
    KEY_CREATED=true
  fi
  [ -s "$PASSPHRASE_FILE" ] || die "passphrase file $PASSPHRASE_FILE is empty."
}

if [ "$ENCRYPTION" = age ]; then
  _ensure_age_identity
  ARCHIVE="${BACKUP_DIR}/ferry_${TIMESTAMP}.tar.gz.age"
else
  _ensure_passphrase
  ARCHIVE="${BACKUP_DIR}/ferry_${TIMESTAMP}.tar.gz.enc"
fi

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
if [ "$ENCRYPTION" = age ]; then
  tar czf - -C "$STAGE" . | age --encrypt --recipient "$AGE_RECIPIENT" --output "$ARCHIVE"
else
  # pbkdf2 with a high iteration count resists offline guessing of a weak
  # passphrase; the generated passphrase is 48 random bytes, so this is defence
  # in depth rather than the primary control.
  tar czf - -C "$STAGE" . \
    | openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt \
        -pass "file:${PASSPHRASE_FILE}" -out "$ARCHIVE"
fi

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
  if [ "$ENCRYPTION" = age ]; then
    echo "  Identity:  ${AGE_KEY_FILE}"
    echo "  Recipient: ${AGE_RECIPIENT}"
  else
    echo "  Passphrase file: ${PASSPHRASE_FILE}"
  fi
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
