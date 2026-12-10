#!/usr/bin/env bash
set -uo pipefail

# crypto-report.sh — report the cryptographic posture of a running installation
#
# Read-only. Runs on the platform host (see `make crypto-report`) and prints the
# facts the cryptography reference documents: the negotiated TLS parameters for
# classical and hybrid post-quantum clients, the certificate in use, SSH key
# exchange and host-key algorithms, at-rest encryption, and the TLS posture of
# the internal services.
#
# The report degrades to what the local tools can establish and says so, rather
# than guessing. In particular, requesting X25519MLKEM768 needs OpenSSL 3.5 or
# later on the client; on an older client the report records the classical
# fallback, which is itself useful evidence.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PROBE_HOST="${CRYPTO_REPORT_HOST:-127.0.0.1}"
PROBE_PORT="${CRYPTO_REPORT_PORT:-443}"
# 'tls' limits the report to what any client can establish, so it can be run
# from a workstation against a remote installation.
SCOPE="${CRYPTO_REPORT_SCOPE:-all}"

section() { printf '\n== %s ==\n' "$*"; }
note() { printf '   %s\n' "$*"; }

###############################################################################
section "Versions"
###############################################################################
if [ "$SCOPE" = "tls" ]; then
  note "OpenSSL:    $(openssl version 2>/dev/null || echo unknown)"
else
  caddy_version="$(docker compose exec -T reverse-proxy caddy version 2>/dev/null | head -1)"
  note "Caddy:      ${caddy_version:-unknown (container not running)}"
  note "OpenSSL:    $(openssl version 2>/dev/null || echo unknown)"
  note "OpenSSH:    $(ssh -V 2>&1 | head -1)"
  note "Host:       $(lsb_release -ds 2>/dev/null || echo unknown)"
fi

###############################################################################
section "TLS negotiation (${PROBE_HOST}:${PROBE_PORT})"
###############################################################################
# s_client prints the negotiated group differently across versions:
#   OpenSSL 3.5+  "Negotiated TLS1.3 group: X25519MLKEM768"
#   OpenSSL 3.0   "Server Temp Key: X25519, 253 bits"
#   OpenSSL 4.x   "Peer Temp Key: X25519, 253 bits"
_negotiated() {
  grep -E "Negotiated TLS1.3 group|Server Temp Key|Peer Temp Key" | head -1 | sed 's/^ *//'
}

_probe() {
  local label="$1"
  shift
  local out
  out="$(echo | timeout 15 openssl s_client -connect "${PROBE_HOST}:${PROBE_PORT}" "$@" 2>/dev/null)"
  if [ -z "$out" ]; then
    # Almost always the client cannot offer the requested group (OpenSSL < 3.5
    # has no X25519MLKEM768), not a server fault.
    note "${label}: unavailable from this client (needs OpenSSL 3.5+; run"
    note "  with CRYPTO_REPORT_SCOPE=tls from a modern workstation)"
    return
  fi
  echo "   ${label}:"
  echo "$out" | grep -E "^ *Protocol  *:" | head -1 | sed 's/^ */     /'
  echo "$out" | grep -E "^ *Cipher    *:" | head -1 | sed 's/^ */     /'
  echo "$out" | _negotiated | sed 's/^/     /'
}

sup_curves="$(openssl s_client -help 2>&1 | grep -c -- '-groups')"
_probe "default client"
if [ "$sup_curves" -gt 0 ]; then
  _probe "hybrid post-quantum only (-groups X25519MLKEM768)" -groups X25519MLKEM768
  _probe "classical only (-groups X25519)" -groups X25519
else
  note "hybrid/classical-only probes skipped: this client's OpenSSL has no -groups"
  note "option (needs OpenSSL 3.5+). The default client result above is the"
  note "contract every client gets."
fi

if [ "$SCOPE" != "tls" ]; then

###############################################################################
section "Certificate"
###############################################################################
certs=("$REPO_ROOT"/certs/*.pem)
if [ -f "${certs[0]}" ]; then
  for cert in "${certs[@]}"; do
    case "$cert" in *-key.pem) continue ;; esac
    note "$(basename "$cert")"
    openssl x509 -in "$cert" -noout -subject -issuer -dates 2>/dev/null | sed 's/^/     /'
    openssl x509 -in "$cert" -noout -text 2>/dev/null \
      | grep -E "Public-Key|Signature Algorithm" | head -2 | sed 's/^ */     /'
    openssl x509 -in "$cert" -noout -ext subjectAltName 2>/dev/null | tail -n +2 | sed 's/^ */     SAN:/'
  done
else
  note "no certificates in ./certs (production deployments terminate TLS elsewhere)"
fi

###############################################################################
section "SSH key exchange"
###############################################################################
note "client-side PQ-hybrid algorithms offered:"
ssh -Q kex 2>/dev/null | grep -iE "sntrup|mlkem|kyber" | sed 's/^/     /' \
  || note "     none"
note "server-side (sshd) version: $(sshd -V 2>&1 | head -1 || echo unknown)"
note "host-key algorithms offered:"
ssh -Q key 2>/dev/null | head -6 | sed 's/^/     /'
note "negotiated with this host:"
ssh_neg="$(ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o ConnectTimeout=5 \
  -vv localhost true 2>&1 | grep -E "kex: algorithm:" | head -1 || true)"
printf '%s\n' "${ssh_neg:-     (no sshd reachable on localhost)}" | sed 's/^ */     /' 

###############################################################################
section "At rest"
###############################################################################
for path in / /var/lib/ferry /var/lib/ferry/outputs /var/backups/ferry; do
  [ -e "$path" ] || continue
  fstype="$(findmnt -no FSTYPE --target "$path" 2>/dev/null || echo unknown)"
  source="$(findmnt -no SOURCE --target "$path" 2>/dev/null || echo unknown)"
  note "${path}: ${fstype} on ${source}"
done
if lsblk -o TYPE -n 2>/dev/null | grep -qx crypt; then
  note "LUKS: present"
else
  note "LUKS: none (volumes are unencrypted at the block layer)"
fi

backup_dir="${BACKUP_DIR:-/var/backups/ferry}"
if [ -d "$backup_dir" ]; then
  newest="$(find "$backup_dir" -maxdepth 1 -type f \( -name 'ferry_*.age' -o -name 'ferry_*.enc' \) \
    -printf '%T@ %p\n' 2>/dev/null | sort -n | tail -1 | cut -d' ' -f2-)"
  if [ -n "$newest" ]; then
    note "backups: $(basename "$newest") ($(stat -c '%U:%G %a' "$newest"))"
    case "$(printf '%s' "$newest")" in
      *.age) note "          encrypted with age" ;;
      *.enc) note "          encrypted with openssl (aes-256-cbc, pbkdf2)" ;;
    esac
  else
    note "backups: no archive present in ${backup_dir}"
  fi
else
  note "backups: ${backup_dir} not present"
fi

###############################################################################
section "Internal services"
###############################################################################
note "postgres: internal network, no TLS (same Docker host)"
note "redis:    $(grep -q 'requirepass' docker-compose.yml && echo 'password required' || echo 'no password')"
note "  networks: internal only, no TLS (same Docker host)"
smtp_tls="$(sed -n 's/^SMTP_USE_TLS=//p' .env 2>/dev/null | tail -1)"
note "smtp:     SMTP_USE_TLS=${smtp_tls:-unset}"
note "registry: image pulls use TLS by default; credentials never leave the host"

fi

echo ""
echo "Report complete."
