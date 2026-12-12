# FERRY — Architecture Summary

## Vision

FERRY is a secure remote analysis platform for epidemiology and other sensitive research data.

The guiding principle is:

> Move the computation to the data, not the data to the computation.

Rather than giving researchers direct access to sensitive datasets, FERRY allows them to develop analyses locally using schema documentation and synthetic data, submit analysis bundles to the data owner, execute those jobs within a secure institutional environment, and receive approved outputs after governance review.

Sensitive data never leaves the institution.

---

## Trust Boundaries

FERRY defines three distinct trust boundaries, each with different privileges and responsibilities.

```
Host
  └── Trusted Runtime (VM)
        └── Analysis Container
```

### Host

The host machine owns the physical or networked storage containing sensitive institutional data. FERRY never knows host paths and never accesses host storage directly. The host is managed by institutional IT and is outside FERRY's operational scope.

### Trusted Runtime (VM)

The deployment runs inside a restricted Linux virtual machine. This is the FERRY platform boundary. The VM contains:

- All FERRY services (frontend, backend, database, worker)
- Docker Engine
- The Resource Registry (database index of registered data resources and execution environments)
- Institutional data resources exposed at a well-known location: `/read-only-data`

How resources arrive at `/read-only-data` (bind mount, NFS, cloud storage) is the deployment's responsibility — never FERRY's.

### Analysis Container

The analysis container is the least-privileged environment. It is intentionally isolated from the Trusted Runtime.

The container must never receive:

- `/read-only-data` — the full institutional data store
- Host storage paths
- The Resource Registry
- Deployment configuration

The container receives only:

| Path      | Purpose                              |
|-----------|--------------------------------------|
| `/work`   | Writable temporary storage           |
| `/data`   | Namespace of authorised resources    |
| `/output` | Writable results directory           |

#### /data — authorised namespace

Each authorised resource appears at:

```
/data/{alias}
```

The Executor constructs this mount point from the provider's `RuntimeConfig` and the resource's alias. The provider describes *what* to expose (source path, type); the Executor decides *where* (`/data/{alias}`).

#### Security boundary

> The analysis container must never receive access to `/read-only-data`.

The Executor enforces this by mounting only the authorised subset. A compromised container cannot enumerate or access unauthorised resources.

### Summary

| Boundary | Contents | Privilege |
|----------|----------|-----------|
| Host | Physical storage, institutional IT | Most privileged |
| Trusted Runtime (VM) | FERRY services, `/read-only-data`, Registry | Medium |
| Analysis Container | `/work`, `/data/{alias}`, `/output` | Least privileged |

This three-layer design ensures that even a fully compromised analysis container cannot access unauthorised data or infrastructure configuration.

---

## Security Constraints

- Researchers never get direct dataset access
- All analysis executes through the Worker in isolated Docker containers
- Datasets mounted read-only in containers
- Two-stage governance: execution approval then output approval
- Never bypass the approval workflow
- Use `Storage`, `Executor`, and `IdentityProvider` interfaces (not coupling directly to implementations)
- Only the optional AI service (Ollama) has outbound network access, and only for model downloads
- IdentityProvider abstraction for authentication; internal PostgreSQL for authorisation
- Capability-based authorisation: policy checks `require_capability()`, not roles
- Project Membership scoping: access requires membership + capability
- Audit trail required for all actions

---

## Deployment Model

Each institution runs its own FERRY instance inside a restricted Linux virtual machine.

```
Institution
└── Virtual Machine
        │
        ├── FERRY Platform
        ├── Local Sensitive Data
        └── Analysis Containers
```

The VM is the trust boundary.

The VM hosts:

- Next.js frontend
- FastAPI backend
- PostgreSQL
- Redis
- Worker service
- Docker Engine

No external system accesses the sensitive data directly.

---

## Platform Components

```
Internet
    │
    HTTPS
    │
Reverse Proxy
    │
────────────────────────────
FERRY
────────────────────────────
Frontend (Next.js)
↓
Backend API (FastAPI)
↓
PostgreSQL
Redis
↓
Worker
↓
Docker Engine
↓
Ephemeral Analysis Containers
↓
Local Sensitive Data
```

---

## Technology Stack

### Frontend

- Next.js
- React
- TypeScript

### Backend

- FastAPI
- SQLAlchemy
- Alembic

### Authentication

- Local Identity Provider (first implementation)
- Email/password with Argon2 hashing
- Server-side sessions backed by PostgreSQL
- HTTP-only secure cookies
- IdentityProvider abstraction for future providers

### Database

- PostgreSQL

Connections are **request-scoped, not session-scoped**: `get_db` yields a
session for one HTTP request and returns the connection when it ends. A user
session is a cookie, not a database connection, so an idle user costs nothing.
The pool is therefore a limit on *concurrent requests*, and a page that fetches
per item spends it quickly.

The pool is sized for the ASGI threadpool (`DB_POOL_SIZE` 10 +
`DB_MAX_OVERFLOW` 20) with a deliberately short `DB_POOL_TIMEOUT` (5s): an
exhausted pool should fail immediately with `503 The platform is busy` rather
than stall every request for half a minute. Connections held for more than 10
seconds are logged with the pool status, which is how a page that keeps a
session while doing non-database work is identified. Pages fetch aggregates in
one request rather than one request per row.

### Queue

- Redis

### Execution

- Docker (via Executor abstraction)

### Deployment

- Docker Compose (initial)

---

## Identity Model

There are four independent concepts:

### User

A User represents an authenticated person. Users may belong to zero or more Projects via ProjectMembership. Users possess a `role` (metadata / seeding hint) and a list of `capabilities` (authoritative).

### Role

A Role is a descriptive label with a default capability template. Roles seed capabilities at user creation time. After that, capabilities become the source of truth — changing a role does **not** silently change existing users.

Four roles exist: `researcher`, `moderator`, `maintainer`, `admin`.

Roles and role–capability mappings are stored in the database (`roles`, `role_capabilities` tables) and seeded by `auth_framework_seeder.seed_auth_framework()`.

### Capability

Capabilities are authoritative. The policy layer authorises capabilities, not roles.

Capability vocabulary:

| Capability | Purpose |
|------------|---------|
| `project.manage` | Create and manage projects |
| `project.members.manage` | Add/remove project members |
| `project.resources.manage` | Attach/detach data resources |
| `bundle.create` | Create and edit analysis bundles |
| `bundle.submit` | Submit bundles for review |
| `bundle.review` | Approve/reject/supersede bundles |
| `execution.run` | Request execution of approved bundles |
| `execution.read` | View execution requests and their status (admin) |
| `execution.cancel` | Cancel pending or running executions |
| `output.review` | Approve/reject output sets |
| `output.release` | Reserved for a future release split; output approval releases automatically |
| `environment.manage` | Manage execution environments |
| `data.manage` | Manage data resources |
| `user.manage` | Manage user accounts (create, update, delete) |
| `user.read` | List and view user accounts (read-only) |
| `terms.manage` | Publish and manage terms of service |
| `settings.manage` | View and update platform settings |
| `audit.read` | Query the audit ledger |
| `build.customize` | Use Custom Build strategy for analysis bundles |
| `governance.self_regulate` | Bypass self-moderation prevention |

The `capabilities` table is materialised from the enum during seeding (the enum is authoritative). Role-derived capabilities are computed at runtime from the user's current role assignments; `user_capabilities` stores only explicitly granted advanced capabilities (such as `build.customize`).

Role templates:

| Role | Capabilities |
|------|-------------|
| researcher | `bundle.create`, `bundle.submit`, `execution.run` |
| moderator | `bundle.review`, `output.review`, `output.release` |
| maintainer | `project.manage`, `project.members.manage`, `project.resources.manage`, `environment.manage`, `data.manage`, `user.read`, `execution.cancel` |
| admin | `user.manage`, `user.read`, `terms.manage`, `settings.manage`, `execution.cancel`, `execution.read`, `audit.read`, `environment.manage`, `data.manage` |

### Advanced Permissions

The `build.customize` capability is a separately grantable permission that controls access to the Custom Build strategy. It is:

- Not assigned to any role by default; it is granted explicitly to individual users.
- Also requires the global `custom_builds_enabled` platform setting, which defaults to false.
- Limited to Dockerfiles that start from the selected environment's `${BASE_IMAGE}` (or a stage derived from it); `ADD` from a URL and arbitrary `FROM`/`COPY --from` images are rejected.
- Enforced at the API layer — users without both see only "Institutional Build" in the UI and receive a policy error if they attempt to submit a Custom Build bundle.
- Still executed on the host Docker daemon until the Sysbox build unification is delivered.

This pattern (a capability that is not part of the standard role template) establishes the model for future advanced permissions.

### Project Membership

ProjectMembership answers one question only: does this User participate in this Project?

- Membership is **scope**, not authorisation.
- No roles, capabilities, or permissions are stored on membership.
- The project creator becomes the first member automatically.
- Access requires: (1) membership in the project, (2) the required capability.

### Institutional Personas

FERRY defines four institutional personas, each with a distinct scope of responsibility. The persona is derived from the user's role and is surfaced in the UI (header, homepage quick actions, Projects list filtering).

| Persona | Role | Responsibilities |
|---------|------|------------------|
| **Researcher** | `researcher` | Create projects, create analysis bundles, submit for review, request execution |
| **Moderator** | `moderator` | All researcher capabilities plus: review and approve/reject bundles, review and approve/reject output sets |
| **Maintainer** | `maintainer` | All moderator capabilities plus: manage execution environments, manage data resources; Custom Build requires a separate grant |
| **Administrator** | `admin` | All capabilities including: user management, terms management, full audit access |

The persona is a UI concept derived from the role. The policy layer never consults personas or roles — it only checks capabilities.

### User Administration

Users are created through the API by users possessing the `user.manage` capability (administrators). The primary workflow is:

```
POST /api/admin/users  { email, display_name, password, role }
```

The CLI (`python -m app.cli create-user`) remains available for scripting but is secondary.

### Identity Validation

The capability model is validated through integration tests (`test_identity_api.py`) that verify each role's capability boundaries:

- Researcher can create projects and bundles, submit for review, request execution. Cannot review outputs or manage users.
- Moderator can review bundles and output sets; approving an output set releases it. Cannot manage users.
- Maintainer can approve/release outputs through the same output review action. Cannot manage users.
- Administrator can perform every capability.

---

## Policy Layer

The policy layer (`app.auth.policy`) exposes three functions:

| Function | Purpose |
|----------|---------|
| `require_capability(user, capability)` | Raise `PolicyError` if user lacks the capability |
| `require_project_membership(db, user, project_id)` | Raise 404 if user is not a project member; returns the Project |
| `require_owner(user, resource)` | Raise `PolicyError` if user is not the resource owner/creator |

Policy is entirely capability-based. Roles are never consulted by the policy layer.

### Runtime Capability Derivation

Capabilities are derived at runtime from the user's current role assignments. A
user with multiple roles receives the union of their templates;
`user_capabilities` stores only advanced capabilities granted explicitly beyond
those templates.

`python -m app.cli role-capabilities` prints the table from
`auth_framework_seeder._ROLE_CAPABILITY_MAP`, which is the source of truth.

Changing a role takes effect immediately and is audited (`user.role.changed`);
granting or revoking an advanced capability is audited
(`user.capability.granted` / `user.capability.revoked`). `build.customize` and
`governance.self_regulate` are not in any role template and are grant-only.

---

## Institutional Infrastructure vs. Researcher Artefacts

FERRY makes a clear distinction between two categories of entities.

### Institutional Infrastructure — Publications (curated by the institution)

The institution publishes authoritative guidance and infrastructure through **repository-backed publications**:

- **Data Resources** — registered institutional data assets. The institution owns and manages the underlying data; FERRY provides the catalogue and access control. Each publication includes schemas, documentation, and representative datasets.
- **Execution Environments** — approved runtimes in which analyses execute. The institution curates the available environments and their contents, publishing base images, Dockerfiles, and local development guidance.
- **Example Analyses** — demonstration bundles showing how to structure analyses against specific resources.
- **Bundle Templates** — reusable bundle structures that researchers can download and adapt.

These are published from YAML manifests on startup. The filesystem is the source of truth; the database is a runtime index. Researchers do not create or modify institutional infrastructure during normal workflows.

### Researcher Artefacts (created by researchers)

- **Projects** — permission boundaries for analysing specific Data Resources.
- **Analysis Bundles** — descriptions of analyses, referencing approved Data Resources and Execution Environments.

Researchers work exclusively with researcher artefacts. They select from available institutional infrastructure but do not define it.

### Domain Model Boundary

- **Institutional assets** (Data Resources, Execution Environments) are registered automatically via lifespan startup from YAML manifests.
- **Researcher artefacts** (Projects, Analysis Bundles, Execution Requests) are created by users through the application. Projects have members (ProjectMembership) in addition to the owner/creator.
- **Internal system artefacts** (AIBundleReview, BuildRequest, ExecutionImage, OutputSet) are created by background tasks and workers during platform operation.
- **Auth framework** (capabilities, roles, role–capability mappings) is seeded by `auth_framework_seeder.seed_auth_framework()` on first use (idempotent).
- **Demo workspace** (optional) can be created by `seed-demo` CLI command — a development tool, not application startup logic.
- **Manifest directories** (`RESOURCE_MANIFEST_DIR`, `ENVIRONMENT_MANIFEST_DIR`) are deployment configuration, not application defaults. Docker Compose sets them for development; production points them elsewhere.

---

## Institutional Publications

The institution publishes authoritative guidance to researchers through **repository-backed publications**. These are read-only from the repository; the database indexes them for researcher discovery.

### Publication Types

| Publication | Location | Content |
|-------------|----------|---------|
| Execution Environments | `execution-environments/{identifier}/` | Base image Dockerfile, manifest, documentation |
| Data Resources | `resources/{identifier}/` | Manifest, schemas, documentation, representative datasets |
| Example Analyses | `examples/analyses/{identifier}/` | Demonstration bundle code, manifest, README |
| Bundle Templates | `examples/templates/{identifier}/` | Reusable bundle structure, manifest |

### Operational State vs. Institutional Knowledge

> **Operational state** belongs in PostgreSQL.
> **Institutional knowledge** belongs in the repository.

Operational state (users, projects, bundles, execution requests, output sets, sessions, audit events, terms acceptances) is created and managed through the application at runtime. The database is the authoritative store.

Institutional knowledge (execution environment definitions, data resource publications, example analyses, bundle templates, schemas, documentation) is maintained in the repository and published to the database as a runtime index. The filesystem is the source of truth.

The database is never the source of truth for institutional knowledge. If the repository and database diverge, the repository wins on the next startup reconciliation.

### Publication Artefacts

Each publication directory may contain:

- `manifest.yaml` — registration metadata (identifier, name, description)
- Artefact files (Dockerfiles, analysis code, schemas)
- `README.md`, `DOCUMENTATION.md`, `SCHEMA.md` — researcher guidance
- `representative/` — representative datasets, published for researchers to develop against locally

Publications are served to researchers through dedicated API endpoints (e.g., `/api/environments`, `/api/resources`, `/api/examples`, `/api/templates`) and are visible in the application UI.

---

## Researcher Lifecycle

The completed researcher journey proceeds through the following stages:

```
Institutional Publications
         │
         ▼
   Bundle Workspace
         │
         ▼
   Submit for Review
         │
         ├── build + static checks (automatic, on submission)
         │     └── failure → back to the workspace with the reason
         ▼
   Institutional Governance
         │
         ▼
   Institutional Execution
         │
         ▼
       Outputs
```

### Stage 1: Discovery

Researchers browse institutional publications to understand what environments and data resources are available, review example analyses, and download bundle templates. All publication content is read-only and repository-backed.

### Stage 2: Preparation

Researchers create an Analysis Bundle within the Bundle Workspace. They select an execution environment, declare data resources, upload analysis code, and configure the entrypoint, interpreter, and arguments. The bundle remains in DRAFT status throughout preparation.

### Stage 3: Submission

The researcher submits the bundle for institutional review. The bundle transitions from DRAFT to SUBMITTED status. No further edits are permitted.

Submission builds the execution environment and runs static checks automatically (see [Submission Checks](#submission-checks)). If either fails the bundle returns to DRAFT with the reason attached.

### Stage 4: Governance

Institutional reviewers approve, reject, or supersede the bundle. Approval is refused until the build is ready and the checks have passed. If approved, the bundle transitions to APPROVED_FOR_EXECUTION and becomes eligible for institutional execution against governed data.

### Stage 5: Execution

Approved bundles are executed against governed data resources within isolated Docker containers. The worker processes execution requests sequentially.

### Stage 6: Output Approval and Release

Execution outputs undergo a single human approval. Approving an Output Set creates the Release Package ZIP and makes results available to the researcher.

For a task-oriented walkthrough of the researcher lifecycle, see the [Quick Start](../getting-started/quick-start.md) guide. For detailed researcher workflows, see the [Researcher Guide](../user-guides/researcher.md).

---

## Data Resources

FERRY does not own, store, or manage scientific data.

A **Data Resource** represents an existing institutional data asset that has been registered for analysis. The institution owns and manages the underlying data; FERRY provides a catalogue of available resources, access control, and secure execution.

For the runtime mount contract (where resources appear inside analysis containers), see the [Data Resources administrator guide](../administrator-guide/data-resources.md#runtime-access-contract).

### Resource Providers

A **Resource Provider** is an abstraction that knows how to make a particular type of data resource available for analysis. Implementations include:

- **CsvProvider** — a CSV file available at a known path
- **DuckDBProvider** — a DuckDB database
- **PostgresProvider** — a PostgreSQL database
- **ExcelProvider** — an Excel workbook
- **ParquetProvider** — a directory of Parquet files

The provider has two responsibilities:

1. **`validate_endpoint(endpoint)`** — is the endpoint configuration well-formed?
2. **`prepare_runtime(endpoint)`** — what mount points and environment variables are needed to expose this resource inside an analysis container?

Providers describe runtime requirements in platform-agnostic terms (`Mount`, `RuntimeConfig`). An Executor (Docker, Kubernetes, Slurm, etc.) translates these into the corresponding infrastructure.

### Resource Identifiers

Every Data Resource has three identifiers with distinct responsibilities:

| Field | Purpose | Stability |
|-------|---------|-----------|
| `id` | Internal database UUID. Auto-generated. | Never changes |
| `identifier` | Stable institutional identity used for registration and reconciliation. Defined in the manifest. | Stable once set |
| `alias` | Stable runtime namespace used inside analysis containers (`/data/{alias}`). Defined in the manifest. | Stable once set |

The analysis always uses the alias. Display names (`name`) can be improved without breaking existing analyses because the runtime contract references `/data/{alias}`, not `/data/{name}`.

The registration service reconciles resources using `identifier` — it is the canonical key for matching manifest entries to database records.

### Registration Process

Data Resources are registered from YAML manifests. The manifest is used to
register the resource; after registration, operational management occurs within
FERRY through the admin API and UI.

```
Load all manifests
  ↓
Validate all manifests (required fields, provider type, endpoint shape)
  ↓
If any manifest is invalid → abort startup
  ↓
For each entry:
  Lookup DataResource by identifier
    ├── Found → skip (never overwrite existing records)
    └── Not found → create new record
```

### Project Resource Allocation

A **Project** represents permission to analyse one or more Data Resources. Projects do not own resources — the relationship is managed through `ProjectResourceAllocation`, a first-class domain object that records the institutional provisioning decision. Each allocation captures who authorised it (`created_by_id`), when it was created (`created_at`), and optionally when and by whom it was revoked (`revoked_by_id`, `revoked_at`). An allocation is active when `revoked_at IS NULL`.

For operational guidance on managing data resources, see the [Data Resources](../administrator-guide/data-resources.md) administrator guide.

---

## Execution Environments

An **Execution Environment** is an institutional asset representing an approved runtime in which an analysis may execute. Like Data Resources, they are curated by the institution — researchers select from available environments rather than specifying arbitrary runtime strings.

Execution Environments define the **institutional execution contract** — they guarantee a specific runtime, filesystem layout, and set of conventions required for governed execution:

- `/analysis` — bundle injection target
- `/data` — resource mount namespace
- `/output` — writable results directory
- `/work` — temporary storage
- `nobody` user — least-privilege execution identity

An Execution Environment is more than a language runtime. It represents an institutional commitment that analyses targeting that environment will execute correctly and securely.

### Execution Contracts

Each Execution Environment defines an **execution contract** — a formal commitment about what the environment guarantees at runtime:

- `/analysis` — bundle injection target (read-write at runtime, sourced from `put_archive`)
- `/data` — resource mount namespace (read-only)
- `/output` — writable results directory
- `/work` — temporary storage (scratch space)
- `nobody` user — least-privilege execution identity

The execution contract is validated by **Execution Environment Acceptance Tests** (`frontend/e2e/execution-environment-acceptance/`). These tests verify that a published environment can install declared dependencies, build a runnable execution image, and produce expected outputs under governed execution conditions. Each environment must pass its acceptance test before it can be considered production-ready.

Execution Environment Acceptance Tests are Tier 3 of the three-tier acceptance test framework. They depend on shared test helpers for institutional workflow (project provisioning, bundle creation, submission, approval/release) but the environment's contract — not the workflow — is the object under test.

### Execution Environment Artefacts

Each Execution Environment is defined by a directory of artefacts in the `execution-environments/` directory:

```text
execution-environments/
├── python-3.13/
│   ├── Dockerfile           # Base image definition
│   ├── manifest.yaml        # Registration manifest
│   └── ...                  # Supporting artefacts
├── python-3.14/
│   └── ...
└── conda/
    └── ...
```

The **filesystem is the authoritative source of truth** for execution environments. The database indexes and caches this information for runtime use, but the artefacts directory is the canonical record. Registration reconciles the database against the filesystem on startup — not the reverse.

Researchers do not create execution environments. They select from the institutional catalogue.

### Researcher Discovery

Researchers can discover available execution environments through the application UI:

- **List page** — all active environments with runtime, description, and image reference
- **Detail page** — full environment details including the curated Dockerfile, local development commands, and published artefact downloads
- **During bundle creation** — environment selector with display names and linked detail pages

This enables researchers to prepare their analysis locally against the institutional runtime before uploading a bundle. The environment detail page shows the configured runtime image and how to build it locally from the Dockerfile.

The `image_reference` is an institution-specified runtime image. During
development it may be built locally from the execution environment's Dockerfile;
in production it refers to an image published to a registry chosen by the
institution.

### Currently Supported Environments

| Name | Runtime | Base Image |
|------|---------|------------|
| Python 3.13 | `python-3.13` | `python:3.13-slim` (NumPy, Pandas) |
| Python 3.14 | `python-3.14` | `python:3.14-slim` (NumPy, Pandas) |
| Conda | `conda` | `mambaorg/micromamba:2.8.1` |

### Environment Model

```
ExecutionEnvironment
├── id              (UUID, auto-generated)
├── identifier      (stable institutional identity)
├── name            (human-readable display name)
├── runtime         ("python-3.13", "conda", etc.)
├── description     (curated package summary)
├── status          ("active", "deprecated")
├── image_reference (Docker image tag)
├── definition_path (path to artefact directory, for debugging)
├── created_at
└── updated_at
```

### Registration

Execution Environments are seeded from YAML manifests on startup, following the same pattern as Data Resources. Registration is idempotent — the manifest directory is rescanned on each startup and new or updated environments are reconciled automatically.

For operational guidance on managing execution environments, see the [Execution Environments](../administrator-guide/execution-environments.md) administrator guide.

---

## Projects

A **Project** is a collaboration space and permission boundary. Researchers create Projects to group related analyses and data resources.

- Projects have a name, description, and owner (creator).
- The owner is automatically added as the first member.
- Members are added by users with the `project.members.manage` capability.
- Project membership is **scope only** — no roles or capabilities are stored on the membership record.
- Data Resources are attached to Projects via `ProjectResourceAllocation`.
- Access to a Project requires: (1) membership in the Project, (2) the relevant capability for the action.

Bundle metadata and contents are editable only by the bundle's creator. Project
membership grants visibility and the capability to act on the project, but not
edit rights over another member's draft bundle.

### Responsibility-Oriented Projects

Projects are surfaced in the UI according to the user's responsibility within the platform, not by flat ownership:

- **Researcher**: sees projects they created or were added to as members.
- **Moderator**: sees all projects with bundles pending review.
- **Maintainer/Administrator**: sees all projects.

The homepage presents role-based quick actions — a researcher sees "Create Project" and "View Bundles"; an administrator sees "Manage Users" and "Audit Log". The header displays the user's persona (derived from their role) for self-identification.

This design prioritises institutional responsibility over implementation detail, making it clear what each user is expected to do on the platform.

For task-oriented guidance on working with projects, see the [Researcher Guide](../user-guides/researcher.md#projects).

---

## Analysis Bundles

An **Analysis Bundle** is a researcher-created artefact that describes an analysis and its requirements. Researchers do not submit arbitrary scripts to the platform — they submit Analysis Bundles. The bundle captures:

- the analysis metadata (name, version, description)
- a reference to an approved **Execution Environment** (selected from the curated catalogue)
- the entry point script and interpreter
- the Data Resources the analysis expects (declared by institutional identifier)
- CLI arguments
- the expected outputs (declared in `outputs.yml` at the bundle root)
- optional configuration parameters
- an explicit **Build Strategy** (institutional or custom)

The bundle is a **researcher artefact**, created within a Project and owned by the researcher who created it.

### Bundle Workspace

Researchers prepare Analysis Bundles in a **Bundle Workspace** — a mutable environment within the application where bundles are created, edited, and configured before submission. The workspace supports:

- **File management**: upload ZIP archives, import files into existing bundles, upload individual files, delete files, clear all contents
- **Execution configuration**: select environment, set entrypoint, interpreter, CLI arguments, version, build strategy
- **Resource declaration**: select data resources allocated to the project
- **AI Review**: generate an optional AI analysis summary (when enabled)
- **Build and checks**: submission status, with the reason when it returns to draft

The workspace is the single source of truth while the bundle is in DRAFT status. Changes are persisted via explicit save actions, and the workspace also saves pending changes automatically before submitting.

### Bundle Model

```
AnalysisBundle
├── id                      (UUID, auto-generated)
├── project_id              (FK → Project)
├── created_by_id           (FK → User)
├── execution_environment_id (FK → ExecutionEnvironment, nullable)
├── name
├── version
├── entrypoint
├── interpreter             ("python" | "shell" | "r")
├── arguments               (CLI arguments string)
├── description
├── source_path             (bundle store path, set after upload)
├── outputs                 (JSON list of expected paths, from outputs.yml)
├── outputs_declared        (true when outputs.yml is present, even if empty)
├── parameters              (JSON, reserved for future use)
├── resource_identifiers    (declared via data_resources relationship)
├── build_strategy          ("institutional" | "custom")
├── build_status            (environment_not_built | building | ready | failed)
├── build_error             (error message if build failed)
├── check_status            (not_checked | pending | passed | failed)
├── check_log               (static check output, shown to the researcher)
├── execution_image_id      (FK → ExecutionImage, set after successful build)
├── created_at
└── updated_at
```

### Build Strategy

Every Analysis Bundle declares an explicit **Build Strategy**. This is a researcher decision, not an inference from bundle contents. The platform never inspects bundle files to determine how the image should be built — the strategy is part of the bundle's metadata and becomes part of its immutable provenance.

Two strategies are currently supported:

| Strategy | Behaviour |
|----------|-----------|
| **Institutional Build** | Uses the curated builder template for the selected Execution Environment. The standard, default path. |
| **Custom Build** | Uses a `Dockerfile` provided in the root of the Analysis Bundle. Required for this strategy; ignored in Institutional Build. |

The strategy is enforced at submission time:

- **Custom Build**: the bundle **must** contain a validated `Dockerfile` at its root, and the platform must have `custom_builds_enabled` set and the submitter must hold the grant-only `build.customize` capability.
- **Institutional Build**: any root-level `Dockerfile` is ignored. The execution mode determines behaviour — not file presence.

The `build_strategy` metadata field is the single source of truth. Bundle contents are not inspected for institutional builds.

#### Custom Build Convention

Custom Build extends the institutional Execution Environment. The supported pattern is:

```dockerfile
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
```

`BASE_IMAGE` is the image reference of the selected Execution Environment. The
Dockerfile may use additional stages derived from `${BASE_IMAGE}`, but it may
not start from an arbitrary base image. `ADD` from a URL and `COPY --from`
referencing an image outside those stages are rejected. This keeps
daemon-side image and URL fetches out of the custom-build path.

#### Capability and setting

Custom Build requires both the grant-only `build.customize` capability and the
global `custom_builds_enabled` platform setting. Custom builds are disabled by
default. An administrator enables them in platform settings and grants the
capability to trusted users; users without both see only "Institutional Build"
in the UI and receive a policy error from the API.

### Governance Lifecycle

Analysis Bundles follow a governed lifecycle:

```
DRAFT
  │ (bundle.submit)
  ▼
SUBMITTED
  │ (bundle.review)
  ├──→ APPROVED_FOR_EXECUTION
  └──→ REJECTED

APPROVED_FOR_EXECUTION
  │ (bundle.review — versioning)
  └──→ SUPERSEDED
```

- **DRAFT** — The bundle is being created/edited. Only the owner can modify it. Strategy may be changed and bundle contents may not yet be consistent with the strategy.
- **SUBMITTED** — The owner has submitted the bundle for review. Submission builds the environment and runs static checks; the bundle becomes approvable once both succeed. No further edits allowed.
- **APPROVED_FOR_EXECUTION** — A reviewer (moderator or above) has approved the bundle. Execution requests can now reference it.
- **REJECTED** — A reviewer has rejected the bundle.
- **SUPERSEDED** — A previously approved bundle has been replaced by a newer version.

Transitions are enforced by `backend/app/workflow/bundle.py`.

Only bundles in `APPROVED_FOR_EXECUTION` status can be used to create Execution Requests.

### Operational Lifecycle

The operational lifecycle starts at submission, because building and checking is
what makes a bundle reviewable:

```
submit
  │
  ▼
Build execution environment  (worker picks up PENDING BuildRequest)
  │
  ├─── Build failed → bundle returns to DRAFT (bundle.returned)
  │
  └─── Build succeeded
          │
          ▼
       Static check (same worker, inline)
          │
          ├─── Check failed → bundle returns to DRAFT (bundle.returned)
          │
          └─── Check passed → SUBMITTED, awaiting review
                  │
                  ▼
               Moderator approves → APPROVED_FOR_EXECUTION
                  │
                  ├─── Automatic execution enabled (default):
                  │      Platform creates the initial Execution Request
                  │      Worker executes → Output Set created (PENDING_REVIEW)
                  │
                  └─── Disabled: the researcher creates it via Run Analysis
```

#### Automatic vs Manual Creation

Automatically created Execution Requests are **ordinary Execution Requests**. They share the same service, validation rules, worker processing, and lifecycle as manually created requests. The only difference is their execution provenance:

| Creation Method | `requested_by_id` |
|----------------|-------------------|
| Automatic (platform) | `WORKER_USER_ID` |
| Manual (researcher) | The authenticated researcher |

#### Researcher-Initiated Subsequent Executions

Researchers remain free to create additional Execution Requests for the same approved bundle at any time by using the existing **Run Analysis** action. This supports re-running analyses as datasets evolve. The manual action is not disabled or replaced when automatic execution is enabled — automatic execution simply removes the need for the first manual request.

#### Design

Automatic execution is not a separate execution model. It is the automatic creation of the initial Execution Request following successful approval and environment preparation. Manual execution remains available for creating subsequent execution requests. There is no distinction between automatically and manually created execution requests beyond their execution provenance.

### AI Analysis Summaries

After a bundle is uploaded, an optional **AI review** may be generated asynchronously. The review provides a natural-language summary of what the uploaded analysis appears to do. This is a non-blocking, advisory feature:

- The review runs as a **background task** immediately after upload.
- Execution never depends on the review succeeding.
- Reviews are **cached per bundle** and reused until explicitly refreshed.

AI assistance is disabled by default (`AI_ASSIST_ENABLED=false`).

For task-oriented guidance on creating and managing bundles, see the [Researcher Guide](../user-guides/researcher.md#analysis-bundles). For configuration details, see [AI Assistance](ai-assistance.md).

---

## Submission Checks

Submitting a bundle builds its environment and then runs a **static check**. The
check establishes that the bundle assembles; it never executes the analysis.
Running unreviewed code is the governed act the platform exists to control, so it
is never a development convenience.

### What each interpreter checks

| Interpreter | Check |
|-------------|-------|
| Python | The entry point compiles (`compile()`). Nothing is imported or run. |
| R | The entry point parses (`Rscript -e 'parse(...)'`). Nothing is evaluated. |
| Shell | `bash -n`: syntax only. |
| Nextflow | `nextflow inspect -format json` (the workflow parses), and the container images the pipeline resolves are compared with those declared in `ferry.yml`. |

### Outcome

- **Passed** — the bundle stays SUBMITTED and becomes approvable.
- **Failed** — the bundle returns to DRAFT with the reason recorded on the bundle
  (`build_error` / `check_log`), the same detail in the build log, an email to the
  creator, and a `bundle.returned` audit event (`reason` = `build_failed` |
  `check_failed`, plus `detail`).

A return is not a rejection. Rejection is a moderator's decision about a reviewed
analysis; a return is a mechanical outcome of building and checking the artefact.

### Approval gate

`approve_bundle` refuses unless `build_status == environment_ready` and
`check_status == passed`. The review queue renders "Awaiting build" or "Awaiting
checks" instead of an approve action, so the gate is visible to the reviewer as
well as enforced by the API.

### Representative datasets

Representative datasets are publication artefacts: they are published for
researchers to download and develop against locally. The platform never runs
them. A validation run would require unbounded execution of unreviewed code with
network access, against data that may not exist in a given installation.

---

## Execution Requests

An **Execution Request** represents the intention to run an approved Analysis Bundle. It is the researcher-facing object, created within a Project by selecting an existing approved bundle.

### Distinction from Analysis Bundles

| Concept | Role |
|---------|------|
| Analysis Bundle | *What* to run — the analysis description, script, and declared data needs |
| Execution Request | *When* to run — an intent to execute a specific bundle with specific parameters |

A single Analysis Bundle may be used to create many Execution Requests.

For task-oriented guidance on requesting execution, see the [Researcher Guide](../user-guides/researcher.md#execution).

### Runtime scratch and quota governance

Executions run on a host-provisioned XFS scratch filesystem with project quotas.
The worker requests an allocation from the host provisioner, mounts it at
`/work` and `/output` (and `/var/lib/docker` for the workflow class), and
releases it when the execution ends. The container rootfs is read-only and the
analysis bundle is bind-mounted read-only at `/analysis`.

Bundles may request a runtime scratch quota. The platform default applies when
there is no request. A moderator approves or adjusts the quota within the
platform maximum at bundle approval; the approved value is snapshotted onto each
ExecutionRequest. Build images are separately limited by the platform build-image
size setting, because the build happens before moderation.

### Request Model

```
ExecutionRequest
├── id                      (UUID, auto-generated)
├── project_id              (FK → Project)
├── analysis_bundle_id      (FK → AnalysisBundle)
├── name                    (human-readable label)
├── timeout_seconds         (default 3600, minimum 60)
├── disk_limit_mb           (approved runtime scratch quota snapshot)
├── parameter_overrides     (JSON dict, reserved for future parameter overrides)
├── status                  (enum: pending, running, completed, failed, cancelled)
├── log                     (execution log text)
├── requested_by_id         (FK → User)
├── created_at
└── updated_at
```

### Status Lifecycle

```
PENDING
  ↓
RUNNING   ←── (worker poll)
  ↓
COMPLETED
 or
FAILED
 or
CANCELLED
```

### Relationship Diagram

```
Project
    ├── AnalysisBundle ──── ExecutionEnvironment
    │         │                    │
    │         └── DataResources    │
    │                              │
    └── ExecutionRequest ──────────┘
              │
              └── OutputSet
                    ├── Output files
                    └── Release Package
```

---

## Output Set Governance

Execution outputs are governed as a collection — the **Output Set** — not as individual files. The governed object is "the result of an execution", and its lifecycle is separate from both the execution request lifecycle and the file metadata.

### Governing Model

```
Execution Request
        │
        ▼
Output Set  (governed artefact)
        │
        ├── Output files (individual artefacts, no lifecycle)
        ├── Execution metadata
        └── Release Package (ZIP, created by approval)
```

### Output Set Lifecycle

```
PENDING_REVIEW
      │ (output.review; approval also releases)
      ▼
RELEASED     ← Release Package created and published
```

The `APPROVED` enum value remains as an internal transition so release can be
split out again in future governance work; it is not observable through the
normal workflow.

Rejection path:

```
PENDING_REVIEW
      │ (output.review)
      ▼
REJECTED
```

- **PENDING_REVIEW** — Execution completed. Moderators inspect all artefacts. Researchers cannot access any outputs.
- **RELEASED** — The Release Package (ZIP) has been created and is available for researcher download. Only released Output Sets are visible to researchers.

Transitions are enforced by `backend/app/workflow/output_set.py`.

### Output Set Model

```
OutputSet
├── id                          (UUID, auto-generated)
├── execution_request_id        (FK → ExecutionRequest, unique, 1:1)
├── status                      (pending_review | released | rejected; approved is internal only)
├── release_package_path        (path to ZIP archive, set on approval)
├── release_package_size        (size in bytes, set on approval)
├── approved_at                 (set when approval is recorded)
├── released_at                 (set when the release package is created)
├── created_at
└── updated_at
```

### Output Model (individual artefacts)

Individual `Output` records are pure file metadata — they carry no lifecycle state:

```
Output
├── id                  (UUID, auto-generated)
├── output_set_id       (FK → OutputSet)
├── filename            ("summary.csv")
├── size                (bytes)
└── created_at
```

### Release Package

When an Output Set is **Released**, the platform creates a ZIP archive containing:

- All output files (preserving directory structure)
- `execution_metadata.json` (execution request details, file listing)

The Release Package is the sole delivery mechanism to researchers. Individual output files are never downloaded separately. Moderators retain the ability to inspect individual artefacts via the admin interface.

The working artefacts on disk (produced by the executor) and the Release Package (the researcher-facing distribution) are kept distinct.

Every Output Set is evaluated by the deterministic release policy at registration and again immediately before the package is built. The report is stored on the Output Set (`policy_report`, `policy_version`) and shown to the reviewer. A block refuses release; a flag is advisory; a non-pass result emits `output_set.policy_flagged`. If the bundle has no `outputs.yml` declaration, the report carries a `missing_outputs_declaration` flag so the reviewer knows the unexpected-file check could not run. Opening a pending Output Set re-evaluates the policy (`stage="review"`), so a report recorded by an older worker image or policy version cannot be mistaken for the current result; the list marks a report whose policy version differs from the current version as needing recheck.

For task-oriented guidance on output governance, see the [Researcher Guide](../user-guides/researcher.md#outputs) and [Moderator Guide](../user-guides/moderator.md#reviewing-output-sets).

---

## Governance Provenance vs Execution Provenance

An important architectural distinction emerged during the implementation of governance independence.

### The Principle

> **Governance decisions are derived from governance provenance, not execution provenance.**

Execution mechanics must never influence governance independence.

### The Provenance Model

Three distinct provenance concepts exist within FERRY:

| Concept | Question Answered | Field | Set When |
|---------|-------------------|-------|----------|
| **Authorship** | Who created this work? | `AnalysisBundle.created_by_id` | Bundle creation |
| **Governance** | Who accepted responsibility for this version entering institutional review? | `AnalysisBundle.submitted_by_id` | Bundle submission |
| **Execution** | Who requested this execution? | `ExecutionRequest.requested_by_id` | Execution request creation |

These are independent facts. None should be inferred from another.

### Governance Independence

The governance independence rule for Output Sets is based on the originating Analysis Bundle's **submission provenance**, not on who requested execution.

> The actor who submitted an Analysis Bundle for institutional review cannot approve, reject, or release the Output Sets generated from that bundle, unless explicitly granted the `governance.self_regulate` capability.

This rule is independent of:
- who requested execution
- whether execution was manual or automatic
- retries
- scheduling
- worker execution

### Why Not Execution Provenance?

Initially, Output Set governance independence was implemented using `ExecutionRequest.requested_by_id`. This appeared to work because, in the original model, execution requests were always created manually by the bundle submitter — the same person fulfilled both roles.

This relationship was **accidental rather than architectural**. The two concepts happen to coincide in the current implementation, but they represent different responsibilities:

- **Execution provenance** answers "Who caused execution to happen?"
- **Governance provenance** answers "Whose work is being governed?"

Those questions intentionally have different answers. Future execution may be automatically triggered, scheduled, retried, or initiated by the system — in all of those cases, the execution requester is no longer the correct actor for governance independence.

The implementation therefore derives the governance instigator from `AnalysisBundle.submitted_by_id` (the person who accepted responsibility for entering the institutional governance workflow), regardless of who requested execution.

### Architectural Rationale

The separation preserves:

- **Truthful audit records**: `ExecutionRequest.requested_by_id` always records who actually caused execution, even when execution is auto-triggered by the system.
- **Explicit lifecycle provenance**: Each provenance field records a distinct lifecycle moment — creation (`created_by`), governance entry (`submitted_by`), and execution (`requested_by`).
- **Future support for automatic execution**: Auto-triggered, scheduled, or retried execution does not introduce an audit anomaly or require special-case governance logic.
- **Consistent governance regardless of execution backend**: Whether execution is handled by Docker, Kubernetes, or a future backend, the governance rule remains unchanged.

### Lessons Learned

One of the recurring design lessons throughout FERRY has been:

> When two concepts happen to coincide in the current implementation, do not model them as the same thing unless they are genuinely the same domain concept.

The bundle submitter and execution requester were usually the same person in early development. Future automatic execution exposed that these represent different responsibilities. Separating them improves both audit integrity and long-term architectural correctness.

### Storage

Output files are written to the execution container's local `/output` directory during analysis. After execution completes, the worker:

1. Retrieves them via the Docker API (`get_archive`) — a **pull** operation from inside the container (trust boundary preserved)
2. Persists them to a shared filesystem volume at `/outputs/{execution_request_id}/{filename}`
3. Creates an `OutputSet` record and registers each file as an `Output` record linked to that set
4. Release Packages are written to `/var/lib/ferry/releases/` during approval

---

## Execution Model

The platform itself never executes user code.

```
Researcher creates Execution Request (Pending)
        │
        ▼
Worker polls Pending → Running
        │
        ▼
DockerExecutor launches ephemeral container
        │
        ├── /analysis  (analysis bundle, via put_archive)
        ├── /data      (authorised resources, read-only bind mounts)
        ├── /work      (temporary writable storage)
        └── /output    (writable, container-local)
        │
        ▼
Container executes analysis
        │
        ▼
Worker captures outputs
        │
        ▼
Container destroyed
        │
        ▼
Worker registers Output records
        │
        ▼
Request → Completed or Failed
```

Each analysis executes inside an isolated container with:

- no internet access
- non-root user
- read-only dataset mounts
- temporary writable workspace
- configurable execution timeout (default 3600s, minimum 60s)
- automatic cleanup after completion

---

## Worker Architecture

The **Worker** is a standalone service that polls for pending work and processes it sequentially: BuildRequests (image construction followed by the static check), then approved bundles awaiting automatic execution, then ExecutionRequests (institutional execution).

The worker does not make governance decisions. It performs operational actions that are consequences of previously completed governance decisions.

### Polling

```
Worker Poll Loop
  │
  ├── 1. Poll: db → Pending BuildRequest
  │         process_build(request)
  │         │
  │         ├── Build + static check passed → bundle ready for review
  │         └── Either failed → bundle returned to DRAFT (bundle.returned)
  │
  ├── 2. Poll: db → approved bundles awaiting automatic execution
  │         If AUTO_EXECUTE is enabled:
  │           create_execution_request(requested_by_id=WORKER_USER_ID)
  │
  └── 3. Poll: db → Pending ExecutionRequest
            execute_request(request)
```

### Interrupted Work

Work that stops reporting progress is interrupted by the worker rather than left
for a human to find:

- **At startup**: builds left `BUILDING` and executions left `RUNNING` by a
  previous process are requeued once (`attempts = 1`). A second interruption
  fails them; a build failure returns the bundle to draft with the usual
  `bundle.returned` audit event, notification and reason.
- **While running**: work that outlives its own recorded `timeout_seconds` (plus
  a grace period) is interrupted the same way, which covers a builder or
  executor that hangs past its timeout.
- **Cancellation**: an execution left `CANCELLING` by a restart is completed as
  `CANCELLED`, because the intent to stop was already recorded.

This is why `attempts` exists on `BuildRequest` and `ExecutionRequest`: the poll
loop only selects `PENDING` work, so without an explicit recovery path an
interrupted task would keep its bundle in "building" and its review queue entry
in "Awaiting build" indefinitely.

When **Automatic execution** is enabled, the worker is responsible for:

- Completing environment builds (as before)
- Automatically creating the initial Execution Request after a successful build (new)
- Executing pending execution requests (as before)

The worker reuses the same `create_execution_request()` service for both automatic and manual execution, ensuring identical validation rules and lifecycle semantics. If the bundle is no longer eligible for execution (e.g., superseded before the build completed), the ValueError from `create_execution_request()` is caught and the build still completes successfully — no execution request is created.

### Institutional Execution

For governed execution against production data resources:

```
Worker
  │
  ├── Resolve: bundle → analysis_dir, entrypoint, data_resources, env
  │
  ├── For each DataResource:
  │     provider.prepare_runtime(endpoint) → Mount + env vars
  │     combine with resource alias → /data/{alias}
  │
  ├── Create container (network_disabled, non-root, no-host-paths)
  │     put_archive(analysis_dir → /analysis)
  │     bind mounts for data resources
  │
  ├── Run with timeout
  │     ↓
  ├── Retrieve /output from container (get_archive)
  │     ↓
  ├── Register OutputSet and Output records
  │     ↓
  ├── Transition to Completed
  │
  └── Failure: capture stderr → Failed
```

### Executor Abstraction

The Worker delegates container management to an Executor interface:

```
Worker
  └── Executor (interface)
        └── run(image, analysis_dir, command, mounts, output_dir, timeout, env) → Result

Implementation:
  └── DockerExecutor (docker-py)
        ├── put_archive for analysis files
        ├── bind mounts for data resources
        ├── network_disabled
        ├── non-root user
        └── timeout enforcement
```

The executor is domain-agnostic. It knows nothing about bundles, resources, or environments — it only knows how to run a container.

### Analysis Delivery

Analysis Bundle files are delivered into the container via Docker's `put_archive` API. The worker copies the bundle's source directory into `/analysis` inside the container.

### Data Delivery

Data Resources use the Provider abstraction. The worker calls `provider.prepare_runtime(endpoint)` for each resource to obtain mount configurations and environment variables. These are passed to the Executor as bind mounts.

---

## Environment Builder

The **Environment Builder** subsystem transforms an Analysis Bundle (its dependency specification and, optionally, a custom build definition) into a reusable Docker image (Execution Image). This separates environment construction from analysis execution.

### Architectural relationship

The Builder is one stage in a pipeline that connects researcher intent to governed execution:

```
Execution Environment        ← institutional runtime contract
        +
Build Strategy               ← researcher decision (explicit metadata)
        +
Analysis Bundle              ← researcher artefact (immutable on submit)
        ↓
Execution Image               ← built artefact (cached by dependency hash)
        ↓
Governed Execution            ← isolated container, least privilege
        ↓
Output Set → Release          ← governed results delivery
```

Each stage is independently governed. The Execution Environment is an institutional asset. The Build Strategy and Analysis Bundle are researcher artefacts. The Execution Image is a system artefact produced by the builder and cached for reuse. Governed Execution and Release are institutional oversight functions.

### Builder abstraction

The builder is a policy-free execution engine. It receives a Dockerfile path and dependency files, builds the image, and returns the result. The builder never decides which Dockerfile to use or whether to apply a custom build — that responsibility belongs to the orchestration layer.

```python
class EnvironmentBuilder(ABC):
    def identifier(self) -> str: ...
    def dependency_hash(self, bundle_path: Path) -> str: ...
    def default_dependency_filename(self) -> str: ...
    @classmethod
    def get_template_dockerfile(cls) -> Path: ...
    def build(self, *, bundle_path, dockerfile, base_image, image_tag) -> BuildResult: ...
```

The orchestration layer (in the worker) selects the Dockerfile:

```
bundle.build_strategy == "custom"
    → dockerfile = bundle_path / "Dockerfile"
bundle.build_strategy == "institutional"
    → dockerfile = builder.get_template_dockerfile()
```

### Curated Dockerfile templates

Institutional templates live in `backend/builder_templates/{builder_type}/Dockerfile`. These are used only when the Build Strategy is Institutional.

### Build pipeline

```
Execution Environment
        +
Build Strategy
        +
Analysis Bundle (dependency + optional Dockerfile)
     ↓
Environment Builder selection (by runtime prefix)
     ↓
Compute dependency hash:
  Institutional → hash(dependency_file)
  Custom       → hash(dependency_file + Dockerfile)
     ↓
Cache lookup: (execution_environment_id, dependency_hash)
     ├── HIT → nothing to do
     └── MISS → Create BuildRequest(status=PENDING)
                   ↓
            Worker polls PENDING → BUILDING
                   ↓
            Orchestration layer selects Dockerfile
              by build_strategy
                   ↓
            builder.build(
                bundle_path=bundle_path,
                dockerfile=dockerfile,   ← explicit, not inferred
                base_image=env.image_reference,
                image_tag=tag,
            )
                   ↓
            ExecutionImage record created (cache)
                   ↓
            BuildRequest → COMPLETED
```

### Two distinct models

| Model | Role |
|-------|------|
| `BuildRequest` | Work item. Status: PENDING → BUILDING → COMPLETED / FAILED. |
| `ExecutionImage` | Cached artefact. Keyed by `(execution_environment_id, dependency_hash)`, which includes the runtime image digest recorded from the image ID — not just its tag, which `bootstrap.sh` can rebuild in place. |

### Provenance

The Build Strategy is recorded on the Analysis Bundle as explicit metadata (`build_strategy`). The dependency hash captures the content of both the dependency file and (for Custom Build) the custom Dockerfile, the runtime identity, and the build-policy fingerprint. The `ExecutionImage` record captures the build outcome. Together, these provide a complete provenance chain for every execution image, regardless of strategy.

### Retention and collection

Execution images are retained while a submitted or approved bundle, or a pending
or building build request, references them. Once no live reference remains, the
image and its stale draft/terminal references are collected immediately.

Output working directories are retained for 30 days after release or rejection;
release packages are never collected. Unreferenced output and staging directories
are collected after a 24-hour grace period. `ferry gc --dry-run` reports the work
and `make prune` performs it in the worker container, where the Docker socket is
available.

---

## Three Distinct Workflows

The platform supports three distinct execution workflows, each with different governance requirements:

### 1. Checks (part of submission)

There is no separate validation step. Submitting builds the environment and runs a
static check; it never executes the analysis.

```
DRAFT bundle → Submit → Build → Static check → SUBMITTED (awaiting review)
                    └──────────── failure ──→ DRAFT (reason, email, bundle.returned)
```

Representative datasets are not used by the platform. They are published for
researchers to develop against locally.

### 2. Build Workflow

Analysis Bundle dependency specifications are transformed into reusable Docker images. The build is driven by the declared Build Strategy (Institutional or Custom):

```
Bundle submitted → BuildRequest created → Worker builds image → ExecutionImage cached
```

The build is part of the submission-to-execution pipeline and is invisible to researchers. It is governed by the `execution_environment_id` and `dependency_hash` cache key.

### 3. Governed Execution Workflow

Approved bundles execute against governed data resources in isolated containers. Outputs pass through two-stage human review before release.

```
Bundle approved → Execution requested → Worker executes → Output Set → Review (approve and release)
```

This is the primary institutional workflow — all governed analyses follow this path.

## Acceptance Test Architecture

Milestone 23 introduces a three-tier acceptance test framework, organised under `frontend/e2e/`:

```
frontend/e2e/
├── acceptance/                    # Tier 1: Persona Acceptance
│   ├── administrator.spec.ts      Proves the admin can manage users, terms, etc.
│   ├── maintainer.spec.ts         Proves the maintainer can manage environments and approve outputs
│   ├── moderator.spec.ts          Proves the moderator can review bundles and outputs
│   └── researcher.spec.ts         Proves the researcher can create projects, bundles, run analyses
├── institution/                   # Tier 2: Institutional Acceptance
│   └── canonical.spec.ts          Proves the full canonical workflow end-to-end
├── execution-environment-acceptance/  # Tier 3: Execution Environment Acceptance
│   ├── python-3.13.spec.ts        Proves python-3.13 honours its execution contract
│   ├── python-3.14.spec.ts        Proves python-3.14 honours its execution contract
│   ├── conda.spec.ts              Proves the conda environment honours its execution contract
│   └── nextflow-25.10.spec.ts     Proves the Nextflow runtime honours its execution contract
└── helpers/                       Shared test infrastructure
```

### Tier 1 — Persona Acceptance

Each persona test validates that a specific institutional role can complete its assigned responsibilities through the UI. These tests do not re-validate the full pipeline — they prove capability boundaries are correctly enforced.

- **Administrator**: create users, publish terms, view audit log
- **Maintainer**: manage environments, approve outputs; Custom Build requires a separate grant
- **Moderator**: review and approve/reject bundles and output sets
- **Researcher**: create projects, create bundles, submit for review

### Tier 2 — Institutional Acceptance

The institutional acceptance test (`frontend/e2e/institution/canonical.spec.ts`) proves the entire platform works as an institutional system. It exercises the complete canonical workflow:

```
1. User authenticates (login)
2. Create a Project
3. Attach a Data Resource to the Project
4. Create an Analysis Bundle (define metadata, select environment, declare resources)
5. Upload bundle ZIP (source code, entrypoint)
6. Submit bundle (DRAFT → SUBMITTED)
7. Review and approve bundle (SUBMITTED → APPROVED_FOR_EXECUTION)
8. Create Execution Request (references the approved bundle)
9. Worker executes analysis (PENDING → RUNNING → COMPLETED)
10. Output Set enters PENDING_REVIEW
11. Review and approve Output Set (PENDING_REVIEW → RELEASED) — Release Package ZIP created
12. Download Release Package (contains outputs + execution metadata)
```

This is a system test — not UI, not API — covering frontend, backend, database, worker, Docker executor, provider abstraction, runtime contract, output registration, download endpoint, and audit ledger.

### Tier 3 — Execution Environment Acceptance

Each execution environment acceptance test verifies that a published EE honours its execution contract. These tests validate that the environment can install declared dependencies, build a runnable execution image, and produce expected outputs under governed execution conditions. Institutional workflow (project provisioning, bundle creation, submission, approval/release) is handled by helpers and is not under test here.

### Feature e2e tests

- `frontend/e2e/custom-build-workflow.spec.ts` — custom build workflow

The Nextflow acceptance test is excluded from CI by name on the command line
(`--grep-invert`), because GitHub's runners cannot initialise `sysbox-fs`. It runs
in every environment that can.

## Notification Architecture

The platform sends responsibility-transfer email notifications to keep the right people informed at the right time. Notifications are triggered by governance actions, not by every data change.

### Events

| Event | Recipients | Content |
|-------|------------|---------|
| `bundle.submitted` | Project members with `bundle.review` capability (excluding the submitter) | Project name, bundle name, submitter, review link |
| `output.released` | Execution requester and bundle creator (excluding the approver) | Project name, bundle name, results link |

### Design Principles

- **Recipient scoping**: Recipients are project members who possess the relevant capability. This avoids spamming unrelated users.
- **Self-exclusion**: The acting user never receives a notification about their own action.
- **Deduplication**: Duplicate recipients are collapsed into a single email.
- **Data minimisation**: Email bodies do not contain sensitive data, analysis code, or output files. They contain only metadata (names, links) sufficient to direct the recipient to the platform.
- **Asynchronous**: Notifications are sent via `BackgroundTasks` — they never block the API response.
- **Configurable**: SMTP settings (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_USE_TLS`) and the deployment domain (`PUBLIC_URL`) are configured through environment variables.

### Implementation

- `app/services/email_service.py` — low-level SMTP sending
- `app/services/email_templates.py` — templated email bodies
- `app/services/notification_triggers.py` — trigger functions called from route handlers
- Requires no additional infrastructure beyond an SMTP relay

For SMTP configuration details, see [Configuration](../administrator-guide/configuration.md#smtp-email-notifications).

---

## Operational Behaviour

### Logging

Logging is configured centrally at startup by `configure_logging()` in `app.core.logging`. The configuration uses Python's `logging.config.dictConfig`:

- **Output**: stderr via `StreamHandler` (compatible with container log aggregation).
- **Format**: `%(asctime)s [%(levelname)s] %(name)s: %(message)s` with UTC timestamps.
- **Level**: Controlled by `LOG_LEVEL` environment variable (default `INFO`).
- **Noise suppression**: `alembic`, `asyncio`, `sqlalchemy.engine`, `uvicorn`, and `uvicorn.access` loggers default to `WARN` to reduce framework noise.

No request bodies, response bodies, authentication tokens, session identifiers, or researcher data are logged.

### Health Checks

`GET /api/health` is an unauthenticated endpoint that verifies platform dependencies:

- **PostgreSQL**: Executes `SELECT 1` via a live database session.
- **Redis**: Connects and issues `PING` with a 3-second socket timeout.

If all dependencies respond, `status` is `"ok"`. If any dependency is unreachable, `status` is `"degraded"` and the affected field is reported as `"disconnected"`. No internal implementation details are exposed.

### Exception Handling

Three global exception handlers provide a safety net for unexpected failures:

| Exception | HTTP Status | Response Body | Logged At |
|-----------|-------------|---------------|-----------|
| `PolicyError` | 403 | `{"detail": "Forbidden"}` | — |
| `ValueError` | 422 | `{"detail": "Invalid request."}` | WARNING |
| `Exception` (fallback) | 500 | `{"detail": "Internal Server Error"}` | ERROR (with traceback) |

Route-specific error handling takes precedence. The global handlers only fire when exceptions escape route-level catch blocks.

### Worker Resilience

The worker runs as a single-threaded polling loop that processes `BuildRequest` (including the static check) and `ExecutionRequest` items in priority order. Three resilience mechanisms prevent the worker from crashing or leaking work:

1. **Database connection backoff**: If the database is unreachable, the worker retries with exponential backoff (1s, 2s, 4s, ..., max 60s). Backoff resets on successful connection.
2. **Outer catch-all**: Any unexpected exception during a poll cycle is logged with a full traceback. The loop continues to the next cycle.
3. **Graceful shutdown**: `SIGTERM` and `SIGINT` cause the worker to complete its current iteration (including any in-flight build or execution) before exiting. Running containers are left for Docker to manage.

Items that fail during processing are transitioned to `FAILED` status in the database. They remain visible to operators through the admin API and are not silently retried.

Identity validation (capability boundaries for each role) is maintained as separate integration tests.

For operational guidance on configuration, logging, and health checks, see [Configuration](../administrator-guide/configuration.md) and [Backup & Recovery](../administrator-guide/backup-and-recovery.md).

---

## Architectural Principles

1. FERRY does not own scientific data.
2. Data Resources represent institutional assets, registered from manifests.
3. Projects represent permission to analyse one or more institutional assets.
4. Providers validate endpoints and prepare execution views.
5. The deployment owns physical storage. FERRY owns the catalogue and execution model.
6. The runtime contract is `/read-only-data`, `/work`, `/data`, and `/output`.
7. Analysis containers receive only authorised resources.
8. Analyses use standard language interfaces rather than an FERRY SDK.
9. Analysis Bundles are researcher artefacts, created within Projects and owned by their authors.
10. Authorisation is capability-based, not role-based.
11. Project Membership is scope only — no roles or capabilities on membership.
12. Two-stage governance: execution approval (bundle review) then output approval (output set review and release).
13. The Release Package is the sole delivery mechanism for research outputs.
14. The Environment Builder is a separate subsystem — execution does not depend on build.
15. **Build Strategy is explicit researcher metadata on the Analysis Bundle. The platform never infers build behaviour from bundle contents.**
16. **The Execution Environment defines the institutional execution contract. Custom Build extends it; it does not create new execution environments.**
17. **Capability enforcement happens at creation and submission, not during approval. The reviewer evaluates the immutable artefact, not the entitlement.**
18. **Operational state belongs in PostgreSQL. Institutional knowledge belongs in the repository.**
19. **Validation checks that a bundle assembles; execution is the governed act. Checks never execute the analysis, and never run before review.**
20. **Representative datasets are repository-backed publication artefacts for local development. They are not DataResource records and the platform does not run them.**
22. **Platform UI is organised around institutional responsibility, not implementation detail. The homepage, Projects list, and header all derive from the user's role.**
23. **Execution Environments define execution contracts validated by dedicated acceptance tests.**
24. **Email notifications are responsibility-transfer alerts, not status updates. They inform the right people at governance transition points, not on every data change.**
25. **The three workflows (Checks, Build, Governed Execution) are architecturally distinct. Checks run as part of submission; execution remains the governed act.**
26. **Governance provenance and execution provenance are separate concerns. Governance decisions derive from submission provenance (`submitted_by`), not from who requested execution (`requested_by`).**
27. **Automatic execution is not a separate execution model. It is the automatic creation of the initial Execution Request after a successful build. Subsequent execution requests continue to use the existing manual workflow unchanged. The worker reuses `create_execution_request()` for both automatic and manual creation, ensuring identical validation rules and lifecycle semantics.**

---

## Future Direction

### Post-MVP

- Pagination on list endpoints
- Role and capability management UI (edit capability assignments)
- OIDC / enterprise IAM integration
- Statistical disclosure control automation
- Kubernetes execution backend
- Federation (cross-institution analysis)
- Quotas, multiple execution backends
- Notification preferences (opt-in/opt-out per event type)
