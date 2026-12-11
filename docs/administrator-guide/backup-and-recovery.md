# Backup & Recovery

Backing up and restoring FERRY institutional state.

## What constitutes an FERRY installation

An FERRY installation consists of several categories of state, each with
different backup requirements:

| Category | Example | Can be recreated? | Must be backed up? |
|----------|---------|-------------------|--------------------|
| Source code | Repository contents | Yes — from Git | No |
| Configuration | `.env` | Partially — secrets are unique | **Yes** |
| Database | Users, projects, bundles, audit events | No | **Yes** |
| Release packages | Delivered output ZIPs | Possibly — from source + data | **Yes** (compliance) |
| Bundle archives | Uploaded analysis files | Yes — re-uploaded by researchers | Optional |
| Execution images | Cached build artefacts | Yes — rebuilt on demand | No |
| Host data resources | Institutional datasets | N/A — managed by institution | Handled separately |
| Platform binary state | Redis queue, Docker build cache | Yes — ephemeral | No |
| Resource/EE manifests | YAML definitions in repository | Yes — from Git (re-registered on startup) | No |

The overall message is:

> The execution environment is disposable. Institutional state is not.

> **Important:** A backup stored on the same VM is not a disaster recovery
> strategy. If the VM is destroyed, the backup is destroyed with it. Always
> transfer backup archives to external or off-site storage immediately after
> creation.

## Backup responsibilities

The backup boundary follows the same architectural distinction used throughout
the platform.

### Platform-owned (included in the backup)

| State | Stored in | Backed up by |
|-------|-----------|--------------|
| PostgreSQL database | `pgdata` Docker volume | `backup.sh` — full `pg_dumpall` |
| Uploaded bundle archives | `/var/lib/ferry/bundles` | `backup.sh` — tarball |
| Execution outputs | `/var/lib/ferry/outputs` | `backup.sh` — tarball |
| Release packages | `/var/lib/ferry/releases` | `backup.sh` — tarball |
| Platform configuration | `.env` in repository root | `backup.sh` — file copy |

### Institution-owned (outside FERRY)

| State | Managed by | Backed up by |
|-------|------------|--------------|
| Institutional datasets | Institution's storage infrastructure | Institution's existing backup process |
| Execution environment base images | Institution's image registry | Institution's registry backup |
| Resource manifests | Git repository | Git hosting provider |
| Execution environment manifests | Git repository | Git hosting provider |

### Audit history

Audit events are stored in the `audit_events` table within the PostgreSQL
database. This means:

- Audit history is **automatically included** in every database backup.
- No separate audit log export or log file backup is required.
- When the database is restored, the full audit history is restored with it.

The audit trail covers all governance-significant actions: project creation,
bundle submission and review, execution requests, output releases, user
administration, and terms publication.

## Backup

### Automated backup

Run the backup from the repository root:

```bash
make backup
```

This creates an encrypted archive containing:
- A full PostgreSQL dump (`pg_dumpall`) — all database state
- Application data files — bundle store, execution outputs, release packages
- Application configuration (`.env`)

The backup is saved to `/var/backups/ferry/` by default. Backups older
than 30 days are automatically removed.

The archive contains the database dump and `.env`, so it is encrypted at rest
(see [Encryption and key custody](#encryption-and-key-custody)). It is written
mode `0600` by the account running the maintenance script.

### Encryption and key custody

Every archive produced by `backup.sh` is encrypted. There is no option to write
a plaintext backup: a plaintext archive contains the database, the application
`SECRET_KEY`, and every released output.

| | Current |
|---|---|
| Tool | `age` |
| Archive name | `ferry_<timestamp>.tar.gz.age` |
| Key | `~/.config/ferry/backup.agekey` |

`age` is required for new backups; its output is authenticated. Archives created
by older releases with the removed `openssl` fallback (`.enc`) can still be
verified and restored, but they are not authenticated, and `restore.sh` warns
when it meets one.

The key is generated automatically on the first backup and printed once. The
path is the home directory of the account that runs the maintenance script —
`ferry` on the VM targets, since `make backup` delegates through
`scripts/platform.sh`. Override it with `BACKUP_KEY_FILE`,
`BACKUP_PASSPHRASE_FILE`, or `FERRY_BACKUP_CREDENTIAL_DIR`.

> **The key is not part of the backup.** It is written outside both the archive
> and `/var/backups/ferry`, precisely because the archive contains `.env`.
> Losing the key makes every archive produced with it unrecoverable. Copy it to
> a secret manager or offline store on the day it is created.

Key rotation: generate a new key, move the old one aside, and keep the old key
until every archive it produced has passed the retention window. Archives are
decrypted individually, so an old archive needs the old key.

Old archives are read by content, not by filename: an unencrypted archive from
an earlier release still restores, but `restore.sh` warns explicitly when it
detects one.

### Verifying a backup

`make verify-backup` decrypts an archive and inspects its payload without
changing platform state:

```bash
make verify-backup FILE=/var/backups/ferry/ferry_20250101_120000.tar.gz.age
```

This answers the two questions that matter before an incident: does the key in
hand open this archive, and does the payload contain a usable database dump?
Run it after key rotation and periodically against the newest archive.

### Transfer backup off the VM

After running the backup, copy the archive to external storage:

```bash
# From the VM, push to external storage
scp /var/backups/ferry/ferry_20250101_120000.tar.gz.age backup-server:/archive/

# Or pull from your workstation
scp ferry@vm-ip:/var/backups/ferry/ferry_20250101_120000.tar.gz.age ./
```

Send the key separately, through a different channel. An archive and its key in
the same location provide no confidentiality.

### What is backed up

#### 1. Configuration (`.env`)

The `.env` file contains secrets (database passwords, signing key, SMTP
credentials) that are generated during installation. If lost, these cannot be
recovered.

**Restore**: Place the backed-up `.env` in the repository root before starting
the platform. The same `SECRET_KEY` must be used so that existing session
cookies can be validated — sessions will expire naturally within their TTL if
the key changes.

#### 2. Database (PostgreSQL)

The database is the authoritative store for:
- User accounts and capabilities
- Projects and project membership
- Analysis bundles and their metadata
- Execution requests
- Output sets and release package metadata
- Audit events
- Terms of service and acceptance records

This data **cannot be recreated** from any other source.

#### 3. Filesystem state

The following directories are captured in the backup tarball:

| Directory | Content | Criticality |
|-----------|---------|-------------|
| `/var/lib/ferry/bundles` | Uploaded analysis archives | Medium — researchers can re-upload |
| `/var/lib/ferry/outputs` | Execution output files | High — execution results |
| `/var/lib/ferry/releases` | Release package ZIPs | High — compliance records |

### What is not backed up

| Component | Reason |
|-----------|--------|
| Docker images (application + EE base) | Rebuildable from Dockerfiles |
| Cached build images | Rebuilt on demand by the worker |
| Execution scratch (`/var/lib/ferry/scratch`, `scratch.img`) | Disposable per-job working space with its own quota |
| Institutional data (`/var/lib/ferry/data`) | Institution-owned; backed up by the institution |
| Resource manifests (`./resources/`) | Managed in Git repository |
| EE manifests (`./execution-environments/`) | Managed in Git repository |
| TLS certificates (`./certs/`) | Regenerated by `setup-certs.sh` |
| Execution context (`.ferry-context`) | Generated, disposable metadata |
| Backup key (`~/.config/ferry/`) | Deliberately excluded — storing it with the archive would defeat the encryption |

## Restoring onto a new installation

Restoring FERRY after complete VM loss requires rebuilding the platform
and restoring state from backup. Restoring the platform is only half of the
process — you must also verify that institutional data mounts are available
before declaring recovery complete.

### Prerequisites

Before beginning, ensure you have:
- The latest backup archive stored off the failed VM
- The backup key that archive was encrypted with, from your separate key store
- Access to the Git repository for the platform code
- Access to the institutional data storage to be mounted

If the key is lost, the archive cannot be recovered. There is no recovery path
for a missing key.

### Step-by-step recovery

#### Step 1 — Provision the new server

Set up a new VM following the [Deployment Guide](deployment.md). Ensure the
host meets the minimum requirements and has Docker Engine and Docker Compose
installed.

#### Step 2 — Clone the repository

```bash
git clone <repository-url> /opt/ferry
cd /opt/ferry
```

#### Step 3 — Restore configuration

Place the backed-up `.env` into the repository root:

```bash
cp /path/to/backup/.env /opt/ferry/.env
```

Do not skip this step — a fresh `.env` with new secrets will invalidate all
existing session cookies and lose access to the database.

#### Step 4 — Configure institutional data mounts

Mount the institutional data resources at the paths expected by the deployment
configuration. This is the same process as the initial deployment — see the
[Data Resources](data-resources.md) guide and [Runtime
Specification](../../vm/runtime.md) for details.

If data mounts are not available at this point, make a note to verify them
during the recovery verification step below. The platform may start without
them, but analysis executions will fail.

#### Step 5 — Build and start services

```bash
./scripts/bootstrap.sh
```

This builds all Docker images, creates storage directories, and starts the
platform services. The platform will register execution environments and data
resources from the manifests in the repository.

#### Step 6 — Restore from backup

Place the backup key where the restore runs — the platform host's maintenance
account, which is `root` on the VM targets — or point at it explicitly:

```bash
export BACKUP_KEY_FILE=/path/to/backup.agekey        # age archives
export BACKUP_PASSPHRASE_FILE=/path/to/backup.passphrase   # openssl archives
```

Confirm the archive is readable before changing any state:

```bash
make verify-backup FILE=/path/to/ferry_20250101_120000.tar.gz.age
```

Then run the restore:

```bash
make restore FILE=/path/to/ferry_20250101_120000.tar.gz.age
```

The restore script:
1. Decrypts the archive in memory (no plaintext copy is written to disk)
2. Stops all services
3. Restores `.env` from the backup if present in the archive
4. Starts PostgreSQL only
5. Restores the database from the SQL dump
6. Restores filesystem state (bundles, outputs, releases) from the tarball
7. Starts all services
8. Runs Alembic migrations
9. Runs health checks

Unencrypted archives from earlier releases still restore; the script detects
them by content and warns that they were written in the clear.

#### Step 7 — Run migrations

The restore script runs `alembic upgrade head` automatically. If the
restoration was from an older backup into a newer version of the platform,
this ensures the schema is up to date.

## Recovery verification

After the platform is running, confirm that recovery is complete:

### Platform health

- [ ] `./scripts/healthcheck.sh` reports all services operational
- [ ] Administrator can log in at the platform URL
- [ ] The `.env` used is the restored copy (not a freshly generated one)

### Database state

- [ ] All expected users are present
- [ ] Projects and their memberships are intact
- [ ] Analysis bundles are visible with correct status
- [ ] Audit events from before the backup are present and correctly attributed
- [ ] New audit events can be generated (e.g., log in and perform an action)
- [ ] The audit hash chain verifies: `make shell` then
      `python -m app.cli verify-audit-chain` in the backend container
- [ ] Terms of service records are present

### Institutional data

- [ ] Data resource mounts are accessible at `/read-only-data`
- [ ] Data resources are registered and `active` in the admin UI
- [ ] Execution environments are registered and `active` in the admin UI

### Operational verification

- [ ] A simple execution completes successfully
- [ ] Release packages are accessible for download

## Host-managed resources

Institutional data resources live **outside** FERRY (see [Data
Resources](data-resources.md)). They are backed up through the institution's
existing storage infrastructure. FERRY's backup script does not include
them.

When restoring onto a new installation, ensure the host-managed data
directories are mounted at the same paths expected by the deployment
configuration. The platform will not fail to start without them, but analysis
executions that reference those resources will fail.

## Next steps

- [Deployment](deployment.md) — production setup
- [Configuration](configuration.md) — environment settings
- [Data Resources](data-resources.md) — understanding the data boundary
