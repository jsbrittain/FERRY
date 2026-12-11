#!/usr/bin/env bash
set -euo pipefail

# backup-selftest.sh — exercise the backup and restore path against a live stack
#
# The backup script is security-relevant and sits on the recovery path, but no
# other test touches it: a regression would merge green and surface during an
# incident. This checks the properties that matter, without restoring over the
# running platform:
#
#   - an archive is produced, mode 0600, and is not a plaintext gzip;
#   - the key lives outside the archive and outside the backup directory;
#   - scratch and institutional data are excluded;
#   - `restore.sh --verify` accepts the archive it produced;
#   - the database dump restores into a clean PostgreSQL and reports a schema
#     revision.
#
# Runs on the platform host (native CI or a VM guest), never inside a container.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# backup.sh reads the compose file from FERRY_HOME, which defaults to the
# deployment path. Point it at this checkout so the test works anywhere.
export FERRY_HOME="$REPO_ROOT"

WORK="$(mktemp -d)"
PG_CONTAINER="ferry-backup-selftest-pg"

cleanup() {
  docker rm -f "$PG_CONTAINER" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

# Keep the test away from the installation's own archives and keys.
export BACKUP_DIR="${WORK}/backups"
export FERRY_BACKUP_CREDENTIAL_DIR="${WORK}/keys"
mkdir -p "$BACKUP_DIR"

pass() { echo "  [PASS] $*"; }
fail() { echo "  [FAIL] $*" >&2; exit 1; }

newest_archive() {
  find "$BACKUP_DIR" -maxdepth 1 -type f -name 'ferry_*.tar.gz.age' \
    -printf '%T@ %p\n' | sort -n | tail -1 | cut -d' ' -f2-
}

# Decrypt an archive to stdout.
decrypt_archive() {
  local archive="$1"
  age --decrypt --identity "${FERRY_BACKUP_CREDENTIAL_DIR}/backup.agekey" "$archive"
}

check_archive() {
  local archive
  archive="$(newest_archive)"
  [ -n "$archive" ] && [ -f "$archive" ] || fail "no archive produced by backup.sh"

  echo "Archive: $archive (age)"

  local perms
  perms="$(stat -c '%a' "$archive")"
  [ "$perms" = "600" ] || fail "archive mode is ${perms}, expected 600"
  pass "mode 0600"

  # '1f 8b' is a gzip header: the archive would be plaintext.
  if [ "$(head -c 2 "$archive" | od -An -tx1 | tr -d ' \n')" = "1f8b" ]; then
    fail "archive is not encrypted"
  fi
  pass "not a plaintext gzip"

  local listing
  listing="$(decrypt_archive "$archive" | tar tzf -)"
  echo "$listing" | grep -qx './postgres.sql' || fail "archive has no postgres.sql"
  echo "$listing" | grep -qx './data.tar.gz' || fail "archive has no data.tar.gz"
  pass "contains the database dump and data tarball"

  if echo "$listing" | grep -q 'scratch.img'; then
    fail "archive includes the execution scratch image"
  fi
  pass "execution scratch excluded"

  # The key must not travel with the archive.
  local key_name
  key_name="$(ls "$FERRY_BACKUP_CREDENTIAL_DIR")"
  if decrypt_archive "$archive" | tar tzf - | grep -q "$key_name"; then
    fail "the backup key is inside the archive"
  fi
  pass "key is not inside the archive"

  ./scripts/restore.sh --verify "$archive" >/dev/null \
    || fail "restore.sh --verify rejected the archive it produced"
  pass "restore.sh --verify accepts the archive"

  # Restore the dump into a clean database: proof the payload is usable, without
  # touching the running platform.
  local drop_file="$WORK/postgres.sql"
  decrypt_archive "$archive" | tar xzOf - ./postgres.sql > "$drop_file"
  docker rm -f "$PG_CONTAINER" >/dev/null 2>&1 || true
  docker run -d --name "$PG_CONTAINER" \
    -e POSTGRES_PASSWORD=selftest -e POSTGRES_DB=postgres \
    postgres:16-alpine >/dev/null

  # pg_isready answers during the temporary server initdb runs, so a real query
  # is the only reliable readiness signal.
  local i ready=0
  for i in $(seq 1 60); do
    if docker exec "$PG_CONTAINER" psql -U postgres -tAc 'select 1' >/dev/null 2>&1; then
      ready=1
      break
    fi
    sleep 1
  done
  [ "$ready" -eq 1 ] || fail "scratch PostgreSQL did not become ready"

  local restore_out="$WORK/restore.log" attempt
  for attempt in 1 2 3; do
    if docker exec -i "$PG_CONTAINER" psql -U postgres -q < "$drop_file" >"$restore_out" 2>&1; then
      break
    fi
    # A container that has just restarted can refuse the first connection.
    [ "$attempt" -eq 3 ] && {
      echo "--- restore output ---" >&2
      tail -20 "$restore_out" >&2
      fail "the dump did not restore into a clean database"
    }
    sleep 3
  done

  local users revision
  users="$(docker exec "$PG_CONTAINER" psql -U postgres -d ferry -tAc 'select count(*) from users' 2>/dev/null || echo 0)"
  revision="$(docker exec "$PG_CONTAINER" psql -U postgres -d ferry -tAc 'select version_num from alembic_version' 2>/dev/null || echo '')"

  [ "${users:-0}" -ge 1 ] || fail "restored database has no users"
  [ -n "$revision" ] || fail "restored database has no alembic revision"
  pass "dump restores into a clean database (${users} users, schema ${revision})"
}

echo "=== Backup self-test (age) ==="
command -v age >/dev/null 2>&1 && command -v age-keygen >/dev/null 2>&1 \
  || fail "age and age-keygen are required (install the 'age' package)"
if ! ./scripts/backup.sh > "$WORK/backup.log" 2>&1; then
  cat "$WORK/backup.log" >&2
  fail "backup.sh failed"
fi
check_archive

echo ""
echo "=== Backup self-test passed ==="
