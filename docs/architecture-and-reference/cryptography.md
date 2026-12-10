# Cryptography Reference

What FERRY relies on cryptographically, what was verified on a running
installation, what is not yet post-quantum safe, and what would change that.

This is an inventory and a roadmap, not a claim of completeness. Reproduce the
current state on any installation with:

```bash
make crypto-report
```

From a workstation, against a remote installation, to test hybrid negotiation
with a modern client (OpenSSL 3.5 or later):

```bash
CRYPTO_REPORT_SCOPE=tls CRYPTO_REPORT_HOST=<host> ./scripts/crypto-report.sh
```

---

## Inventory

| Asset | Protection | Algorithm | Lifetime | Retention of protected data |
|---|---|---|---|---|
| Public HTTPS (Caddy) | TLS 1.3 | Hybrid **X25519MLKEM768** by default, AES-128-GCM; classical X25519 available | Session | Request/response, short |
| TLS certificate | RSA-2048, SHA-256 signatures | Development: mkcert local CA. Production: deployment's ACME CA | 825 days (mkcert), 90 days (ACME) | — |
| Operator SSH | OpenSSH | Hybrid **sntrup761x25519-sha512** by default; host keys ed25519/RSA-2048/ECDSA | Session | Commands and file transfers |
| Backups | age (X25519 recipient) or OpenSSL AES-256-CBC + PBKDF2 (600k) | Key outside the archive, in the maintenance account's home | Until rotated | **Long** — dump, `.env`, outputs |
| At rest | Filesystem permissions only | ext4, no block-layer encryption | — | **Long** — database, outputs, releases |
| Internal services | Docker `internal` network | No TLS; Redis requires a password | — | Short-lived |
| SMTP | Optional STARTTLS | `SMTP_USE_TLS=true` | Session | Notification metadata only |
| Registry pulls | HTTPS | Registry TLS and tokens | Session | Build-time images |
| Application auth | Argon2id password hashes, random session IDs, SHA-256 digests | Not a migration target: Grover gives a quadratic speed-up, and 256-bit primitives remain adequate | — | Sessions |

Deliberately **not** cryptographically protected:

- **Audit ledger integrity beyond the chain.** Each event carries its position
  and a SHA-256 hash linked to its predecessor, and a trigger refuses `UPDATE`
  and `DELETE`, so an edited or removed event is detected by
  `ferry verify-audit-chain`. What it does not stop is a database owner who
  disables the trigger and recomputes the whole chain; closing that needs
  checkpoints signed with a key held outside the database, which is not
  attempted here.
- **Internal service traffic.** Postgres, Redis and Caddy-to-backend traffic are
  plaintext on the Docker bridge — see [Internal services](#internal-services).

---

## Verified negotiation

Captured on a Multipass installation (Ubuntu 24.04, Caddy 2.11.9) on
10 December 2026.

**From the installation itself** (OpenSSL 3.0.13, which cannot offer MLKEM):

```text
default client:
  Protocol  : TLSv1.3
  Cipher    : TLS_AES_128_GCM_SHA256
  Server Temp Key: X25519, 253 bits
```

**From a workstation with OpenSSL 4.1:**

```text
default client:
  Protocol  : TLSv1.3
  Cipher    : TLS_AES_128_GCM_SHA256
  Negotiated TLS1.3 group: X25519MLKEM768

hybrid post-quantum only (-groups X25519MLKEM768):
  Negotiated TLS1.3 group: X25519MLKEM768

classical only (-groups X25519):
  Peer Temp Key: X25519, 253 bits
```

Two conclusions matter:

1. **Hybrid post-quantum key exchange is already in use** for clients that
   support it. Nothing was configured for this; Caddy 2.11.9 (Go 1.24) prefers
   `X25519MLKEM768` by default, and the pin in #53 keeps that predictable.
2. **Classical clients still connect**, on TLS 1.3 with X25519. The fallback is
   intact, which is why the same endpoint serves older browsers and API clients.

The certificate on this installation is development-only: mkcert-issued,
RSA-2048, `sha256WithRSAEncryption`, valid to 2029, SAN set to the VM address.
Production deployments should obtain a real certificate; see the roadmap.

**SSH**, from the installation:

```text
client-side PQ-hybrid algorithms offered:
  sntrup761x25519-sha512@openssh.com
negotiated with this host:
  debug1: kex: algorithm: sntrup761x25519-sha512@openssh.com
```

So operator access already uses a hybrid post-quantum key exchange. What it does
**not** have is a post-quantum host key: SSH host-key signatures are ed25519,
RSA or ECDSA. OpenSSH has no production PQ host-key algorithm, so this is a
recorded limitation rather than an unaddressed defect.

`mlkem768x25519-sha256` needs OpenSSH 9.9 or later on the server; Ubuntu 24.04
ships 9.6, which offers `sntrup761x25519-sha512` instead. The stronger variant
arrives with the base OS, not with FERRY.

---

## Harvest-now, decrypt-later exposure

Ranked by how long the protected data must stay confidential:

1. **Institutional datasets.** Decades. They are the reason the platform exists
   and the highest-value target. FERRY does not own their storage, so their
   encryption is the institution's decision.
2. **Released output packages.** Years, as compliance records.
3. **Backup archives.** They contain the database, `.env` and outputs. An
   archive copied offsite today must stay confidential as long as any of those
   do. This is why backups were the first thing encrypted (#56).
4. **Audit ledger.** Long retention, but confidentiality matters less than
   integrity — which is not cryptographically protected today.
5. **Session traffic.** Minutes; a recorded handshake is not valuable on its own.

---

## Internal services

| Service | Transport | Authentication | Rationale |
|---|---|---|---|
| Postgres | Docker `internal` network, plaintext | Password | Only the backend and worker reach it, on the same host |
| Redis | Docker `internal` network, plaintext | `requirepass` | Same |
| Caddy → backend | Docker bridge, plaintext | None needed | Same host, same trust boundary |
| SMTP relay | TLS when `SMTP_USE_TLS=true` | Credentials in environment | Leaves the host |
| Registry | HTTPS | Tokens | Leaves the host |

Adding TLS inside the Docker bridge would not change the threat model: a process
that can read that traffic can also read the container's environment and the
Docker socket. The honest position is that internal TLS is unjustified until the
services are separated onto hosts, at which point it stops being optional. This
is the same single-host assumption recorded for scratch permissions (#58).

---

## At rest

The installation's volumes are ext4 without block-layer encryption; `make
crypto-report` prints `LUKS: none` on a default Multipass deployment.

Options, with what each actually buys:

- **Full-disk LUKS at provisioning.** Protects a stolen VM image or disk, which
  is the realistic loss mode for an appliance. Does not protect against a
  compromised host. Costs: either an unattended-boot key on the same host
  (defeating the point) or manual intervention at reboot.
- **Encryption at the storage layer** (institution-managed volumes, cloud disk
  encryption). Same benefit, no FERRY involvement, and the right answer when
  institutional datasets are mounted from managed storage.
- **Application-level encryption** of outputs or the database. Not viable for
  PostgreSQL Community, which has no transparent data encryption; doing it in
  the application would break queryability of the ledger.
- **Backups.** Already encrypted, with the key kept separately (#56).

Recommendation: document the residual for VM deployments, and treat LUKS as a
deployment choice with an explicit key-custody decision, not a code change.
Backups remain the priority because they leave the host.

---

## Crypto-agility policy

| Item | Owner | Rotation | Notes |
|---|---|---|---|
| TLS certificate | Deployment | ACME (90 days) or on demand for mkcert | Never share a key between installations |
| SSH host keys | Deployment | On rebuild | Record fingerprints out of band |
| Backup key | Maintainer | On compromise or staff change | Keep the old key until its archives expire |
| `SECRET_KEY` | Administrator | On compromise | Invalidates all sessions |
| Database/Redis passwords | Administrator | On compromise | Rotate together with `.env` and backups |

Rules:

- **No algorithm pinning.** Rely on the defaults of a pinned Caddy and the
  distribution's OpenSSH. Pinning freezes a good choice and hides its
  deprecation.
- **No downgrade below TLS 1.2.** TLS 1.3 is what every current client uses;
  TLS 1.2 remains reachable for compatibility and should be revisited on a
  stated date.
- **Version pins are part of the crypto policy.** `caddy:2.11.9-alpine` is
  pinned so negotiation evidence stays meaningful; dependency updates from #60
  that touch Caddy or OpenSSL are TLS reviews, not routine merges.
- **Re-inventory annually**, and whenever the base OS, Caddy, OpenSSL or
  OpenSSH majors change.

---

## Roadmap

**Tier 1 — transport and backups (mostly done).**

| Item | State |
|---|---|
| Encrypt backups, key separated from the archive, restore tested | Done (#56, #65) |
| Pin the TLS terminator so negotiation is reproducible | Done (#53) |
| Record negotiation evidence for classical and hybrid clients | This document |
| Enable `SMTP_USE_TLS` on deployments that relay mail | Deployment checklist item |
| Hash-chain the audit ledger and refuse mutation at the database | Done — SHA-256 chain, append-only trigger, `ferry verify-audit-chain`. Signed checkpoints remain future work |

**Tier 2 — hybrid post-quantum transition (follows the platform, not FERRY).**

| Item | Trigger |
|---|---|
| `mlkem768x25519-sha256` for SSH | Base OS with OpenSSH ≥ 9.9 |
| Keep Caddy/Go and OpenSSL current so the hybrid group stays negotiated | Dependency updates (#60) |
| Client compatibility review for hybrid-first | When a supported client regresses |

**Tier 3 — post-quantum signatures (not practical yet).**

| Item | Trigger |
|---|---|
| PQ or hybrid TLS certificates | CAs issuing ML-DSA certificates and browsers/CT logs accepting them |
| PQ SSH host keys | OpenSSH shipping a PQ host-key algorithm |

Neither Tier 3 item is actionable today. Recording the trigger conditions is the
deliverable; deploying a PQ certificate the ecosystem cannot validate would
reduce security, not increase it.

---

## Non-goals

- Replacing Argon2id or SHA-256. Both are outside the practical reach of a
  quantum adversary with Grover's algorithm at their disposal.
- Deploying post-quantum certificates before CA and browser support exists.
- Replacing Docker or Sysbox for cryptographic reasons.
- Encrypting internal bridge traffic on a single-host deployment.

## Related

- [Security](security.md) — trust boundary, container hardening, backups
- [Backup & Recovery](../administrator-guide/backup-and-recovery.md) — key custody and restore
- [Configuration](../administrator-guide/configuration.md) — where `SECRET_KEY` and SMTP settings live
