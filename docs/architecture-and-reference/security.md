# Security Model

## Trust Boundary

Each institution deploys FERRY inside a restricted Linux virtual machine.

The VM contains:

* frontend
* backend
* database
* worker
* audit logs
* Docker Engine
* local datasets

Sensitive data never leaves this environment except through approved outputs.

---

## Execution

Each submitted analysis executes inside an ephemeral Docker container with:

* non-root user
* no external network access
* read-only dataset mounts
* temporary writable storage (`/work`, `/output`)
* configurable CPU, memory, and PIDs limits
* configurable execution timeouts
* container destroyed after completion
* no access to the host's full `/read-only-data` — only authorised subset

---

## Authentication

Authentication uses the **IdentityProvider** abstraction.

The first implementation (`LocalIdentityProvider`) provides:

* email/password authentication
* Argon2 password hashing
* server-side sessions backed by PostgreSQL
* HTTP-only secure cookies
* configurable session TTL and absolute maximum lifetime
* rate-limited login attempts (configurable window and threshold)

Session cookies are named `__Host-ferry_session` when the installation is
served over HTTPS and `session_id` otherwise. `SECURE_COOKIE` can override the
derivation from `PUBLIC_URL`; reads accept either name so a deployment can move
between them without logging everyone out.

Every mutating request must carry `X-FERRY-CSRF: 1`. The frontend sends it;
`POST /api/auth/login` is exempt because no session exists yet. Requests without
a session are left to the auth layer, which answers 401.

Login attempts are limited per (client IP, email) with a per-IP exponential
penalty, backed by Redis with a bounded in-memory fallback. Bundle uploads carry
a per-user limit.

Sessions slide on use (`SESSION_TTL_SECONDS`) but expire after
`SESSION_IDLE_SECONDS` of inactivity and never outlive `MAX_SESSION_TTL_SECONDS`
from creation. A password, role or capability change invalidates existing
sessions. Passwords must be at least 12 characters.

MFA and institutional SSO are not yet available.

Additional identity providers may be implemented behind the same
abstraction without changing application code.

---

## Authorisation

Authorisation is **capability-based**, not role-based.

The policy layer (`app.auth.policy`) provides three functions:

| Function | Purpose |
|----------|---------|
| `require_capability(user, capability)` | Raise `PolicyError` if user lacks the capability |
| `require_project_membership(db, user, project_id)` | Raise 404 if user is not a project member |
| `require_owner(user, resource)` | Raise `PolicyError` if user is not the resource owner |

### Runtime Capability Derivation

Capabilities are assigned at user creation time by copying from the role's
capability template. After creation, capabilities become independent of the
role. Changing a user's role does **not** alter existing capabilities.

This means:

- Role templates are a **seeding convenience**, not an authorisation mechanism.
- The `UserCapability` records in the database are the source of truth.
- An administrator can grant individual capabilities beyond the role template
  (e.g., giving a researcher `build.customize` for a specific project).

### Advanced Permissions

The `build.customize` capability is a separately grantable permission that
controls access to the Custom Build strategy. It is:

- Not assigned to any role by default; an administrator grants it explicitly.
- Also requires the global `custom_builds_enabled` platform setting, which
  defaults to false.
- Limited to Dockerfiles that start from the selected environment's
  `${BASE_IMAGE}` (or a stage derived from it); `ADD` from a URL and arbitrary
  `FROM`/`COPY --from` images are rejected.
- Enforced at the API layer — users without both the capability and the setting
  see only "Institutional Build" in the UI and receive a policy error if they
  attempt to submit a Custom Build bundle.
- Still executed on the host Docker daemon until the Sysbox build unification is
  delivered.

### Capability Enforcement

Capabilities are authoritative. Roles seed capabilities at user creation
time, after which capabilities are independent. The policy layer never
consults roles.

For a task-oriented guide to user and capability management, see the
[Users & Roles](../administrator-guide/users-and-roles.md) administrator guide.

Project Membership is **scope only** — it answers "does this user
participate in this project?" without storing roles or capabilities.

Access requires both:
1. membership in the project
2. the relevant capability for the action

The capability vocabulary includes 21 capabilities defined in
`app.models.capability.Capability`:

`project.manage`, `project.members.manage`, `project.resources.manage`,
`bundle.create`, `bundle.submit`, `bundle.review`, `execution.run`,
`execution.read`, `execution.cancel`, `output.review`, `output.release` (reserved),
`environment.manage`, `data.manage`, `user.manage`, `user.read`,
`terms.manage`, `settings.manage`, `audit.read`, `build.customize`,
`governance.self_regulate`

---

## Approval Workflow

The platform has a two-stage approval gate. Each gate governs a
different artefact and requires moderator (or above) review.

### Stage 1: Execution Approval

```
Researcher creates bundle → SUBMITTED
Moderator reviews → APPROVED_FOR_EXECUTION or REJECTED
```

Only bundles in `APPROVED_FOR_EXECUTION` status may be used to create
execution requests.

### Stage 2: Output Approval

```
Execution completes → Output Set PENDING_REVIEW
Moderator approves → RELEASED (ZIP package created, results available)
Researcher downloads ZIP
```

### Output Release Policy

Every Output Set is checked by a deterministic policy when the worker registers
it and again immediately before the release package is built. The report is
stored on the Output Set (`policy_report`, `policy_version`) and shown to the
reviewer.

Checks cover declared outputs versus actual files, blocked extensions and
executable or archive content, per-file and total size limits, tabular row and
column caps, possible identifiers, encoded blobs, and size or file-count
anomalies against the previous release.

A finding is a **flag** (advisory; release proceeds) or a **block** (release is
refused). A non-pass result emits an `output_set.policy_flagged` audit event
with the rules that fired. The local LLM advisory is separate and optional; the
policy runs regardless. The checks are heuristics and complement human review.

---

## Audit

All governance-significant actions are recorded in an append-only audit
ledger:

* user creation
* project creation and membership changes
* resource allocation and deallocation
* bundle lifecycle transitions (created, submitted, approved, rejected, superseded)
* execution lifecycle transitions (requested, started, completed, failed, cancelled)
* output set lifecycle transitions (created, approved, rejected, released)

Audit events are immutable, attributable to an authenticated actor
(or system user), associated with a project and governed resource, and
accompanied by structured metadata.

The ledger is hash-chained: every row records its position and a SHA-256 hash
over its contents linked to the previous event, so an edited or removed event
breaks the chain. A database trigger refuses `UPDATE` and `DELETE`. Verify with
`python -m app.cli verify-audit-chain`, which reports the first divergence.

Privilege changes are audited: `user.role.changed`, `user.capability.granted`,
`user.capability.revoked` and `user.password.changed`. Query pagination orders
by `(occurred_at, sequence)`, so equal timestamps cannot reorder across pages.

The ledger can be anchored outside the database:

```bash
make anchor-audit          # sign the current ledger head
make verify-audit-anchor   # verify the signature and the chain
```

Anchors and the signing key live in the maintenance account
(`~/.config/ferry/audit-anchors`, `audit-anchor-key.pem`). Point
`FERRY_AUDIT_ANCHOR_DIR` at off-host or write-once storage and schedule
`make anchor-audit` daily (cron or a systemd timer). An anchor makes a
wholesale chain rewrite detectable: a database owner can recompute the chain
but cannot reproduce the signature without the key.

This detects tampering rather than preventing it: a database owner can disable
the trigger and recompute the chain. Closing that gap requires checkpoints
signed with a key held outside the database, which is future work.

---

## Backups

A backup archive contains the PostgreSQL dump, `.env` (therefore `SECRET_KEY`
and the administrator password), released output packages, and uploaded
analysis code. It is treated as institutional secret material, not as an
operational artefact:

- **Encrypted at rest.** `scripts/backup.sh` encrypts every archive with `age`,
  whose output is authenticated. There is no plaintext mode and no
  unauthenticated fallback; the script refuses to run without `age`. Archives
  created by older installations with the removed `openssl` fallback can still
  be verified and restored, but `restore.sh` warns that they are not
  authenticated.
- **Key separated from data.** The key lives in the maintenance account's home
  directory, outside both the archive and the backup directory. Storing it with
  the archive would provide no confidentiality, because the archive holds
  `.env`.
- **No plaintext staging survives.** The dump and the `.env` copy are staged in
  a mode-`0700` temporary directory that is removed on exit, and the archive is
  encrypted as a stream rather than assembled in the clear.
- **Disposable state excluded.** Execution scratch (including the loopback
  image) and the institutional data mount are excluded, so archives stay small
  and do not duplicate institution-owned data.

Cipher suites, key lifetimes and the post-quantum migration path are recorded
in the [Cryptography Reference](cryptography.md), together with the verified
negotiation on a running installation.

---

## Email Notifications

The platform sends responsibility-transfer email notifications triggered by
governance actions. These have specific security properties:

- **Recipient scoping**: Recipients are project members who possess the
  relevant capability. This prevents information disclosure to unrelated users.
- **Self-exclusion**: The acting user never receives a notification about
  their own action.
- **Deduplication**: Duplicate recipients are collapsed into a single email.
- **Data minimisation**: Email bodies contain only metadata (names, links)
  sufficient to direct the recipient to the platform. Analysis code, output
  files, and sensitive data are never included.
- **No sensitive data in transit**: Notification emails are sent via SMTP,
  which should be configured with TLS (`SMTP_USE_TLS=true`).
- **Authentication required**: The SMTP relay credentials are stored in
  environment variables and are never exposed through the application API.

---

## Container Hardening

Analysis containers are configured with:

* `cap_drop=["ALL"]` — no Linux capabilities
* `no-new-privileges` — prevents privilege escalation
* disabled networking
* configurable memory, CPU and PID limits
* `SecurityOpt=no-new-privileges:true`
* a read-only root filesystem for both execution classes
* bind-mounted quota-backed `/work` and `/output` directories
* tmpfs for `/tmp` and `/run`

The workflow class runs its own Docker daemon inside Sysbox, and that daemon
needs to create a cgroup. Sysbox refuses to do so on a read-only root filesystem
unless `sysbox-mgr` runs with `--relaxed-read-only`, which re-enables writes to
the kernel-owned paths Sysbox manages (cgroup, binfmt) without relaxing the
container's own filesystem — a write to `/opt` inside the container still fails
with `EROFS`. `scripts/setup-sysbox.sh` provisions the flag and
`scripts/healthcheck.sh` reports when it is missing.

With both classes read-only, a job's writable state is confined to the
quota-backed mounts: `/work`, `/output`, and the workflow class's
`/var/lib/docker`. Task containers spawned by the workflow class's inner daemon
also keep their rootfs there, so they inherit the same quota.

Standard Docker builds run on the host daemon, whose data root is not
quota-backed. They are bounded by three checks rather than a quota:

- **Admission.** A build starts only with `min_free_disk_gb + build_headroom_gb`
  free, so it never begins with just the floor remaining.
- **An in-flight headroom guard**, sampled every two seconds, aborts the build
  when free space reaches `min_free_disk_gb` — the same floor at which new work
  is refused.
- **Retention** of the BuildKit cache (`gc_build_cache_retention_hours`, pruned
  by `ferry gc`). Cache belongs to no execution image, so image GC never
  touches it; without this it grows for the life of the host.

The guard exists because transient build storage is unconnected to the final
image size: a measured 3 GiB intermediate `RUN` produced a 132 MiB image while
moving ~1.9 GiB of guest disk.

**This is an accepted residual, not a bound.** A standard build executes the
dependency install hooks of its packages — arbitrary code — so a hostile or
careless dependency set can consume disk until the guard fires. The platform is
protected (the database keeps its floor, and queued work pauses), but a build
can still take the guest down to that floor. The alternatives — a quarantine
build daemon with a quota-backed data root, or a local registry — are recorded in
#62. They become necessary if builds stop being a single-tenant concern.

### Build sandbox

Builds run untrusted code — dependency install hooks and custom Dockerfiles —
so *where* they run is a policy decision, not an implementation detail.
`app/builders/sandbox.py` resolves a `BuildPolicy` from configuration and every
builder consumes it:

- **Python / Conda** build with `docker build` on the host daemon.
- **Nextflow** builds inside a Sysbox container with an inner daemon, then
  commits the result.

The policy records the sandbox strategy, the network, the configured limits and
whether those limits were actually applied. The applied policy is recorded on
the `BuildRequest` and in the build log, so a build can be explained after the
fact. The Sysbox build also honours the headroom guard while it pulls images.

Builds run on the same local daemon as the static check and execution.
`BUILD_DOCKER_HOST` is not supported: a separate build daemon would produce an
image the check and executor cannot see. The host-daemon path also does not
expose build-container memory limits through the Docker SDK, so those bounds
apply to container-based builds only; the provenance records
`limits_applied=false` for Python/Conda.

`BUILD_NETWORK_MODE` names the network a build may use. It is not, by itself,
an egress allowlist, and the current default is the unrestricted bridge.
Tightening egress is tracked separately.

Custom Build is disabled by default and requires both the global
`custom_builds_enabled` setting and the grant-only `build.customize`
capability. When enabled, the Dockerfile must start from the selected
environment's `${BASE_IMAGE}` (or a stage derived from it); `ADD` from a URL
and arbitrary `FROM`/`COPY --from` images are rejected. The build still runs on
the host daemon until the Sysbox build unification is delivered.

Runtime images are provisioned by `bootstrap.sh` with the same
`BUILD_NETWORK_MODE` where the build backend supports it (`none` or `host`).
The `docker build` CLI uses BuildKit, which cannot apply `bridge` or a custom
network name to a single build; those fall back to the default build network
with a warning. Per-bundle builds use the Docker SDK's classic builder, which
does support the configured network. Runtime images always build on the local
daemon, because that is the daemon the worker uses.

Python bundles may pin dependencies with hashes
(`pip-compile --generate-hashes`). The builder installs `requirements.txt`
unchanged, so pip enforces the hashes and the resolved set is reproducible.
`uv.lock` and `conda-lock` are not supported by the current runtime images,
which ship pip and micromamba respectively.

### Scratch provisioning

The host runs a root-owned XFS scratch provisioner with a Unix-socket API. The
socket is restricted to the Docker group, which is already root-equivalent
because the worker has the Docker socket. The provisioner installs from
`/usr/local/lib/ferry`, not from the mutable repository tree.

Standard execution gets its own group (a numeric gid from `300000`, which needs
no `/etc/group` entry) and its own `work` and `output` directories, owned
`root:<gid>` with mode `2770`. The container receives that gid as a
supplementary group, so it can use its scratch without world access, and one
job's group cannot read or write another's.

The **workflow class is the exception**: it runs as root inside a Sysbox user
namespace, and the job's gid is not mapped there — `group_add` makes the
container fail to start (`setup user: invalid argument`). Its scratch therefore
stays accessible on the host (`2777`), and its boundary is the user namespace
itself, as it was before per-job groups. Nested task containers inherit that
namespace, not a job group.

What this does not change: the platform account and `root` can still read job
scratch — the isolation is between jobs, not against the host. Job directories
created by an older provisioner are world-writable until they are released or
reused, at which point the provisioner rewrites them to `2770`.

Because the layout is the provisioner's, it must match the worker:
`bootstrap.sh` and `upgrade.sh` both reinstall and restart it (`setup-storage.sh`)
before the new containers start.

### Foreign-architecture emulation

Many research images are published only for `linux/amd64`, so FERRY enables
foreign-architecture emulation by default. A host that only permits native
images can set `EXECUTION_EMULATION_ENABLED=false`; in that case a bundle with a
non-native image fails at build time with an actionable message.

The execution path has two independent requirements:

- the Docker host must have the QEMU user-mode runtime and binfmt assets
  (`scripts/setup-emulation.sh`);
- for the workflow class, Sysbox namespaces `binfmt_misc`. The entrypoint first
  probes whether the host already provides foreign execution to the inner
  daemon; if not, a privileged nested helper registers the handler inside the
  workflow container before Nextflow starts. The helper is a trusted, preloaded
  image and has no network.

The helper is privileged only inside the Sysbox user namespace; it does not
receive the host Docker socket. The outer workflow container retains
`cap_drop=ALL` and `no-new-privileges`. Emulation requires Linux kernel 6.7 or
later for namespaced `binfmt_misc`; `setup-emulation.sh` fails fast on older
kernels.

### Emulation cost

Emulation is transparent when it works and easy to underestimate when it is slow.
Measured on an arm64 Multipass guest with QEMU user-mode, hashing 400 MB inside a
container:

| | Start-up | 400 MB SHA-256 |
|---|---|---|
| native (`linux/arm64`) | 180 ms | 421 ms |
| emulated (`linux/amd64`) | 211 ms | 2044 ms |

Subtracting start-up, that is roughly **7.6× the CPU time**. The ratio is worst
for CPU-bound work; I/O-bound phases and package installation are closer to
native, and a job that starts quickly can still spend most of its time emulated.

Practical consequences:

- Prefer an image with a native variant. Leave `platforms:` unset and resolution
  picks native whenever the image publishes it.
- When a bundle must run emulated, expect runtimes several times longer than the
  same analysis natively, and treat the execution timeout accordingly. The
  timeout is per execution and is not scaled by platform.
- The build log states how many image platforms will run under emulation, so the
  cost is visible before approval rather than during the first execution.

The platform and digest of every resolved task image are recorded on the
execution image, included in the `execution.started` audit event, and written to
`execution_metadata.json` in released output packages.

Resolution is per image, not per pipeline. A bundle may pin an individual image
to a platform in `ferry.yml`:

```yaml
images:
  - ubuntu:24.04
  - amd64/debian:bookworm-slim

platforms:
  ubuntu:24.04: linux/amd64
```

The precedence is per-image pin, then the manifest-wide `platform` key, then
`auto`. A pin outside the host's allowed set is a build error naming
`EXECUTION_EMULATION_ENABLED`, because the alternative is a container that
cannot start. Pins participate in the execution-image cache key, so changing a
pin rebuilds rather than reusing an image resolved under the old policy.

A pipeline may set its own platform (`containerPlatform` in `nextflow.config`).
That directive is cross-checked against the resolved platforms at build time: if
it names a platform an image did not preload at, the build is rejected with both
values in the message. The check is a text scan, so a directive built from
`${…}` is reported as unchecked rather than guessed at.

The pipeline configuration is part of the execution-image cache key for the same
reason. Without it, a changed `nextflow.config` would reuse an image built for
the previous one, and the checks that read it would be skipped along with the
build.
