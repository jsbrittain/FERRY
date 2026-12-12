# Testing

## Philosophy

FERRY's testing strategy follows a layered approach. Each layer validates a different concern, from individual function correctness through to end-to-end institutional workflow.

The layers are:

```
Unit tests          — individual functions, models, and utilities
Integration tests   — service-layer behaviour against a real database
Smoke tests         — API-level "is the stack alive" checks
e2e acceptance      — browser-based system validation
```

## Unit Tests

Unit tests cover individual functions, utility code, model validation, and workflow state machines. They require no database and no running services.

```
python -m pytest backend/tests/unit -v
```

Key areas:

- Workflow state transitions (`backend/app/workflow/`)
- Capability model and vocabulary
- Email template rendering
- Bundle fingerprint computation
- ZIP extraction and security validation (symlink rejection, path traversal blocking)

## Integration Tests

Integration tests validate service-layer behaviour against a real PostgreSQL database and Redis instance. They use a dedicated `ferry_test` database for isolation.

```
python -m pytest backend/tests/integration -v
```

Key areas:

- Identity validation (capability boundaries for each role)
- User management CRUD
- Project membership lifecycle
- Audit event recording and query
- Terms governance (publish, accept, enforce)
- Build-on-submit, static checks and return-to-draft
- Alembic upgrade consistency against model metadata (temporary database,
  including server-default comparison)

Integration tests require PostgreSQL + Redis running on localhost with the `ferry_test` database created:

```
createdb ferry_test
```

## Smoke Tests

Smoke tests verify that the full API stack is alive and responding:

```
python -m pytest backend/tests/smoke -v
```

Smoke tests auto-skip if the full stack is not available. They are intended for deployment verification.

## e2e Acceptance Tests

Acceptance tests are organised under `frontend/e2e/` in a three-tier hierarchy:

```
frontend/e2e/
├── acceptance/                    # Tier 1: Persona Acceptance
├── institution/                   # Tier 2: Institutional Acceptance
├── execution-environment-acceptance/  # Tier 3: Execution Environment Acceptance
└── helpers/                       Shared test infrastructure
```

All acceptance tests require the full stack to be running. They are executed with Playwright:

```bash
make playwright              # run Tier 2 (institutional acceptance)
make playwright CMD=e2e/acceptance/researcher.spec.ts
```

### Shared Helpers

`frontend/e2e/helpers/` contains reusable test infrastructure:

- `auth.ts` — login helper
- `setup.ts` — test data provisioning (users, projects, bundles, terms)
- `zip.ts` — in-memory ZIP archive creation
- `ee-helpers.ts` — execution-environment-specific helpers (provision project, create bundle, poll build/execution, approve outputs, verify archives)

### Tier 1 — Persona Acceptance

Four persona acceptance tests, one per institutional role. Each validates that a specific role can complete its assigned responsibilities through the UI.

| Test | Role | What it proves |
|------|------|----------------|
| `researcher.spec.ts` | researcher | Can create projects, create bundles, submit for review |
| `moderator.spec.ts` | moderator | Can review and approve/reject bundles and output sets |
| `maintainer.spec.ts` | maintainer | Can manage environments and approve outputs; Custom Build requires a separate grant |
| `administrator.spec.ts` | admin | Can create users, publish terms, view audit log |

These tests do not re-validate the full pipeline. They prove capability boundaries are correctly enforced and the UI surfaces the right actions for each role.

### Tier 2 — Institutional Acceptance

A single test (`frontend/e2e/institution/canonical.spec.ts`) that proves the entire platform works as an institutional system. It exercises the complete canonical workflow:

1. Login with admin credentials
2. Publish platform terms
3. Create a project
4. Attach a data resource to the project
5. Create an analysis and upload a bundle
6. Submit the bundle (DRAFT → SUBMITTED)
7. Approve the bundle (SUBMITTED → APPROVED_FOR_EXECUTION)
8. Run the analysis (PENDING → RUNNING → COMPLETED)
9. Approve and release the Output Set (PENDING_REVIEW → RELEASED)
10. Download the Release Package
11. Verify the ZIP contains expected output + execution metadata
12. Verify audit events are visible in the admin Audit Log

This is a system test covering frontend, backend, database, worker, Docker executor, provider abstraction, runtime contract, output registration, download endpoint, and audit ledger.

### Tier 3 — Execution Environment Acceptance

Four execution environment acceptance tests, one per published environment. Each verifies that the environment honours its execution contract.

| Test | Environment | What it proves |
|------|-------------|----------------|
| `python-3.13.spec.ts` | Python 3.13 | Can install pip dependencies, build image, execute, produce outputs |
| `python-3.14.spec.ts` | Python 3.14 | Can install pip dependencies, build image, execute, produce outputs |
| `conda.spec.ts` | Conda | Can install conda dependencies, build image, execute, produce outputs |
| `nextflow-25.10.spec.ts` | Nextflow 25.10 | Can preload declared images, run a nested workflow, and produce outputs |

The Nextflow environment carries an additional acceptance test for the workflow
platform policy:

| Test | What it proves |
|------|----------------|
| `nextflow-mixed.spec.ts` | One pipeline, two images, two platform decisions: a multi-arch image resolves native while an amd64-only image resolves to `linux/amd64` in the same job. |

`nextflow-mixed.spec.ts` asserts both layers. Each task checks its own
`uname -m`, so a wrong container fails the job; the release package's
`execution_metadata.json` is then checked for the resolved platform per image
and the emulated platform set. The second assertion is the one that proves the
policy rather than its outcome, because a pipeline-wide platform decision could
still produce plausible outputs while resolving one image incorrectly. On an
amd64 host both images resolve natively and the emulation assertion inverts
rather than being skipped.

`nextflow-25.10.spec.ts` also proves the execution disk contract: a task that
allocates 3 GiB against a 2 GiB job quota must fail with "No space left on
device". It uses `fallocate` rather than `dd` because a multi-gigabyte buffered
write is charged to the task's memory cgroup, so the task is OOM-killed before
the disk quota is reached — the failure would prove the wrong bound.

The same file proves the platform contract: a `nextflow.config` that asks for a
platform its declared image will not run at must be rejected at build time with
both platforms named, rather than failing later inside the task container.

Institutional workflow (project provisioning, bundle creation, submission, approval/release) is handled by helpers and is not under test here. Each test focuses on the environment's runtime contract.

### Feature e2e Tests

- `frontend/e2e/custom-build-workflow.spec.ts` — validates the Custom Build strategy end-to-end

The Nextflow acceptance tests (`nextflow-25.10.spec.ts` and
`nextflow-mixed.spec.ts`) are excluded by name on the CI command line because
GitHub runners cannot initialise `sysbox-fs`; they run in every environment that
can.

## Quick Reference

| Command | What it runs | Prerequisites |
|---------|-------------|---------------|
| `python -m pytest backend/tests/unit -v` | Unit tests | None |
| `python -m pytest backend/tests/integration -v` | Integration tests | PostgreSQL + Redis + `ferry_test` |
| `python -m pytest backend/tests/smoke -v` | Smoke tests | Full running stack |
| `make test` | Unit + integration + worker + limits + smoke | PostgreSQL + Redis + `ferry_test` |
| `make test-backend` | Backend unit + integration (in container) | Running installation (Multipass or OrbStack) |
| `make test-limits` | Real-Docker resource-limit enforcement | Running stack and execution images |
| `make test-backup` | Backup encryption, key separation, exclusions, `--verify`, and a dump restored into a clean database | Running stack (host Docker) |
| `make playwright` | Institutional acceptance | Full running stack |
| `make playwright CMD=e2e/acceptance/researcher.spec.ts` | Researcher persona acceptance | Full running stack |
| `make playwright CMD=e2e/acceptance/moderator.spec.ts` | Moderator persona acceptance | Full running stack |
| `make playwright CMD=e2e/acceptance/maintainer.spec.ts` | Maintainer persona acceptance | Full running stack |
| `make playwright CMD=e2e/acceptance/administrator.spec.ts` | Administrator persona acceptance | Full running stack |
| `make playwright CMD=e2e/execution-environment-acceptance/python-3.14.spec.ts` | Python 3.14 EE acceptance | Full running stack |
| `make playwright CMD=e2e/execution-environment-acceptance/python-3.13.spec.ts` | Python 3.13 EE acceptance | Full running stack |
| `make playwright CMD=e2e/execution-environment-acceptance/conda.spec.ts` | Conda EE acceptance | Full running stack |
| `make playwright CMD=e2e/execution-environment-acceptance/nextflow-25.10.spec.ts` | Nextflow EE acceptance | Full running stack with Sysbox |
| `make playwright CMD=e2e/execution-environment-acceptance/nextflow-mixed.spec.ts` | Mixed native/emulated workflow acceptance | Full running stack with Sysbox |
