# Installation

How to install FERRY for evaluation, development, or deployment.

## Before you begin

| Requirement | Why |
|-------------|-----|
| Git | Clone the repository |
| Make | The supported administration interface |
| [Multipass](https://multipass.run) | The Linux VM that hosts the platform (default target) |
| [mkcert](https://github.com/FiloSottile/mkcert) | Optional: locally trusted HTTPS certificates |

**Multipass must be installed before the first installation.**

```bash
# macOS
brew install --cask multipass

# Linux
sudo snap install multipass

multipass version
```

`make install` creates the VM; do not create it by hand. The default VM is named
`ferry` and runs Ubuntu 24.04 with 2 CPUs, 4 GB RAM, and 60 GB disk. Override
with `MULTIPASS_CPUS`, `MULTIPASS_MEMORY`, `MULTIPASS_DISK` if you need more
headroom (image builds and the optional AI model are the heavy consumers).

You do **not** need Docker, Python, Node.js, PostgreSQL or Redis on the host.
Everything runs inside the VM.

mkcert is optional. With it, FERRY generates browser-trusted certificates for
the VM's address; without it, a self-signed certificate is used and browsers
warn once.

## Choose the right entry point

| You want to | Use | Notes |
|-------------|-----|-------|
| Evaluate FERRY or develop locally | `make install` | Multipass VM, the default |
| Rebuild/reseed during development | `make dev` | Restart + reseed, preserves data |
| Run the test suites | `make test`, `make playwright` | Requires a running installation |
| Deploy to a server | `make deploy` | Installs over SSH; see [Deployment](../administrator-guide/deployment.md) |
| Run on a CI runner | `make ci` | Native Docker; **not** an installation path |

### Multipass VM (default)

```bash
make install
```

This is the recommended path for evaluation and local development: a clean,
isolated Linux VM that mirrors a production host.

### OrbStack VM (alternative)

```bash
make install TARGET=orbstack
```

OrbStack must already be installed. Use it if you already run OrbStack and
prefer not to install Multipass.

### Native Docker is for CI, not installation

`make install TARGET=native` exits with an error by design. Native Docker is the
execution backend used by `make ci` on CI runners that already provide a Docker
daemon; it is not a supported installation target. If you need FERRY on a Linux
server, use `make deploy` (see below).

## What `make install` does

1. **Create the VM** — provisions the Multipass instance if it does not exist.
2. **Generate `.env`** — secure defaults if the file is missing; existing
   configuration is preserved.
3. **Provision the host** — installs Docker Engine and the Sysbox runtime in the
   VM. Sysbox is required by the Nextflow workflow class (nested containers).
4. **Build images** — application images and the execution-environment images
   (Python 3.13, Python 3.14, Conda, Nextflow).
5. **Start services** — Caddy, frontend, backend, PostgreSQL, Redis, worker.
6. **Apply migrations** — Alembic brings the schema to the current revision.
7. **Seed institutional state** — execution environments, data resources, the
   auth framework, and the administrator account.
8. **Health check** — verifies the services are operational.

## Finding the address

The platform is served over HTTPS at the address recorded in `.ferry-context`:

```bash
sed -n 's/^FERRY_REACHABLE_URL=//p' .ferry-context
```

With Multipass this is the VM's IP (`https://192.168.64.x`), not `localhost`.
OrbStack and native Docker use `https://localhost`.

If the VM's address changes (for example after a restart), regenerate the
certificate with `make certs`.

## Administrator credentials

| Field | Value |
|-------|-------|
| Email | `admin@ferry.local` |
| Password | `ADMIN_PASSWORD` in `.env` |

```bash
grep ADMIN_PASSWORD .env
```

## Evaluation accounts and demo data

```bash
make seed-demo
```

Creates the evaluation personas (researcher, moderator, maintainer) and demo
data, and prints their credentials. Follow the [Quick Start](quick-start.md) for
the guided workflow.

## Development and testing

| Command | What it does |
|---------|--------------|
| `make dev` | Restart services and reseed institutional + development data (idempotent) |
| `make restart` | Rebuild and restart services, keeping all data |
| `make build SVC=frontend` | Rebuild one service |
| `make logs` | Tail container logs |
| `make shell` | Shell on the platform host |
| `make test` | Unit tests natively, then integration, worker and smoke tests in the stack |
| `make playwright` | Acceptance tests (needs a running installation) |
| `make stop` / `make start` | Stop/start the platform |

The test suites and `make playwright` need a running installation
(`make install`, or `make dev` afterwards). `make test` creates and uses the
`ferry_test` database inside the VM; you do not create it by hand.

See [Local Development](local-development.md) for the edit–build–run loop.

## Deployment

Production deployment installs over SSH into a host you provision:

```bash
make deploy        # scripts/install.sh on VM_HOST in VM_DIR
make deploy-dev    # same, with development seeding
```

`VM_HOST`, `VM_USER` and `VM_DIR` are Make variables (defaults
`ferry.local`, `ferry`, `/opt/ferry`). The host must run Docker with the Sysbox
runtime for the Nextflow execution class; the installer provisions both. Set
`PUBLIC_URL` to the institution's domain before installing, and provide TLS
certificates for that domain.

See [Deployment](../administrator-guide/deployment.md) for the host requirements
and the full checklist.

## Configuration file

`.env` is created automatically at the repository root. It contains:

| Variable | Purpose | Generated |
|----------|---------|-----------|
| `ADMIN_PASSWORD` | Administrator account password | Yes, if not set |
| `POSTGRES_PASSWORD` | Database credential | Yes |
| `REDIS_PASSWORD` | Redis credential | Yes |
| `SECRET_KEY` | Application signing key (min 32 chars) | Yes, if not set |
| `PUBLIC_URL` | Canonical external URL | Default: `https://localhost` |
| `SMTP_HOST` | SMTP relay for email notifications | Optional |
| `SMTP_PORT` | SMTP port | Default: 587 |
| `SMTP_USER` | SMTP username | Optional |
| `SMTP_PASSWORD` | SMTP password | Optional |
| `SMTP_USE_TLS` | TLS for SMTP | Default: true |

To regenerate all secrets, delete `.env` and run `make install` again.

## Public URL

`PUBLIC_URL` is the canonical external address used in email links and redirects.
For local evaluation the default is fine; for production set the institution's
domain:

```
PUBLIC_URL=https://ferry.institution.edu
```

For Multipass installations the reachable URL is the VM IP, recorded in
`.ferry-context` and used for certificates; `PUBLIC_URL` remains yours to set.

## Uninstalling

```bash
make uninstall
```

Stops the platform, removes the VM (or Docker resources), and preserves the
repository and `.env`. To fully reset, delete `.env` first and reinstall.

## Next steps

- [Quick Start](quick-start.md) — guided tutorial through the institutional workflow
- [Local Development](local-development.md) — contributing to FERRY
- [Deployment](../administrator-guide/deployment.md) — production installation
- [Configuration](../administrator-guide/configuration.md) — detailed configuration reference
