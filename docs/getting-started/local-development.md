# Local Development

Setting up a local development environment for contributing to FERRY.

## Before you start

Complete an installation first — it creates the Multipass VM and the execution
context that every other make target depends on:

```bash
brew install --cask multipass   # macOS
sudo snap install multipass     # Linux
make install
```

See [Installation](installation.md) for prerequisites, VM sizing, and how to
find the platform's address.

## Development workflow

The standard edit–build–run cycle is:

```bash
make dev
```

This restarts the application services and reseeds institutional and development
data (personas, the test database). It is faster than reinstalling and preserves
your working data.

For a single service:

```bash
make build SVC=frontend   # rebuild and restart the frontend only
make build SVC=backend    # rebuild and restart the backend only
```

Deployment builds the **production** backend image (runtime dependencies only);
`bootstrap.sh` selects it. `make ci` builds the **development** target so the
running container also carries the test tooling. To rebuild a development
backend explicitly:

```bash
FERRY_BACKEND_TARGET=development make build SVC=backend
```

The frontend runs on Node 24 (`.nvmrc`, and `frontend/Dockerfile`). Use it for
anything you run from `frontend/` — `npm ci`, the Playwright suite, a local
`next dev`. Next 16 requires Node 20.9 or later, and the container is not the
only place the version matters: a mismatch shows up as a confusing build or
test failure rather than an obvious one.

`make upgrade` is a **deployment** operation, not a development one: it takes a
pre-upgrade backup, then runs `git fetch`, `git checkout main`, `git pull` inside
the platform host before rebuilding and migrating. On a mounted development repo
that switches the working tree to `main` — unpushed commits stay on their branch,
but the running code is no longer the branch you were testing. Use `make dev` or
`make build SVC=…` to iterate on a branch.

The stack runs in the VM (Multipass by default, OrbStack as an alternative).
Logs and a shell:

```bash
make logs      # tail all container logs
make shell     # interactive shell in the VM
```

The repository is mounted into the VM at `/opt/ferry`, so edits on the host are
visible to the containers immediately; `make build` rebuilds the image when code
changes.

## Code quality

| Command | What it does |
|---------|--------------|
| `make format` | Auto-format code (ruff for Python) |
| `make lint` | Static analysis (ruff check) |
| `make fix` | Auto-fix all fixable lint issues |

## Testing

| Command | What it runs | Requirements |
|---------|--------------|--------------|
| `make test` | Unit tests on the host, then integration, worker and smoke tests in the stack | Running installation |
| `make test-backend` | Backend integration suite inside the container | Running installation |
| `make test-execution` | Worker integration suite inside the container | Running installation |
| `make test-smoke` | HTTPS smoke tests against the deployment | Running installation |
| `make playwright` | Acceptance suite (personas, institution, execution environments) | Running installation + browsers |

`make test` creates and uses the `ferry_test` database inside the VM; it does not
need a database on the host. The Playwright specs are executed from `frontend/`:

```bash
cd frontend
npx playwright test e2e/acceptance/researcher.spec.ts
```

See [Testing](../architecture-and-reference/testing.md) for the full reference,
including which specs CI excludes and why.

## Backend development

Edits are picked up by the running stack after `make build SVC=backend`. For
direct work with the backend tooling, from `backend/`:

```bash
pip install -e ".[dev]"       # install dev dependencies (host Python)
alembic upgrade head          # apply pending migrations
alembic revision --autogenerate -m "description"  # create a new migration
```

The backend applies pending migrations on startup, so a rebuild is usually
enough.

## Database changes

SQLAlchemy models are the source of truth for the schema. When you modify a
model:

1. Generate a migration: `alembic revision --autogenerate -m "description"`
2. Review the generated file in `alembic/versions/`
3. Apply: `alembic upgrade head`
4. Verify with tests

During active development, the migration chain is periodically squashed. The
current development baseline is `baseline_2026_12`. Databases created before
that squash must be recreated with `make dev-drop-db`; the application will not
silently upgrade across a removed development revision. See AGENTS.md for the
current policy.

## Resetting

| Command | Effect |
|---------|--------|
| `make dev-drop-db` | Drop and recreate the schema (destructive, development only) |
| `make dev-destroy` | Stop and remove containers, keeping the VM |
| `make uninstall` | Remove the VM and the installation (keeps `.env`) |

## VM runtime reference

For the runtime specification (filesystem layout, networking, hardware
minimums), see [vm/runtime.md](../../vm/runtime.md).

## Next steps

- [Architecture](../architecture-and-reference/architecture.md) — system design
- [Testing](../architecture-and-reference/testing.md) — testing strategy and runner reference
- [API Reference](../architecture-and-reference/api.md) — REST API endpoints
