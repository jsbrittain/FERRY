# Execution Contract — Nextflow 25.10

This environment runs a Nextflow workflow and lets it create its own task
containers. It is the **workflow execution class**: the job container hosts a
Docker daemon, and Nextflow's `docker` executor spawns task containers inside it.

## Platform requirements

The job container is created with the Sysbox runtime (`sysbox-runc`), which
gives it a user namespace and a virtualised `/proc` and `/sys`. Without Sysbox a
nested daemon cannot start. Sysbox is installed by guest provisioning; see
`scripts/bootstrap.sh` and `scripts/healthcheck.sh`.

Foreign-architecture task images (for example `linux/amd64` on an arm64 guest)
require QEMU user-mode support and Linux 6.7 or later. The entrypoint probes
whether the host already provides the foreign platform to the inner daemon. If
it does not, the entrypoint registers the handler inside a privileged nested
helper before starting Nextflow. The host can disable this policy with
`EXECUTION_EMULATION_ENABLED=false`.

## Filesystem

| Path | Purpose | Permissions |
|------|---------|-------------|
| `/analysis` | Bundle source (workflow, `bin/`, `data/`, `params/`) | Read-only to the workflow |
| `/data` | Authorised data resources | Read-only |
| `/work` | Nextflow launch directory and work directory | Read-write |
| `/output` | Analysis results, harvested after the run | Read-write |

## Container images

Task images are **preloaded into this image** at build time, from the `images`
declared in the bundle's `ferry.yml`. Execution has no network, so an image that
is not preloaded cannot be pulled: the preloaded set is the allowlist. A
workflow that references an undeclared image fails at task submission.

## Network

No egress at any level. The job container has no network, and task containers
inherit that. The inner daemon is started with `--iptables=false`.

## Resource limits

| Resource | Scope |
|----------|-------|
| Memory | The job's cgroup; every nested container is charged to it. Hard limit: swap is disabled. |
| CPU | The job's cgroup, shared among nested processes |
| PIDs | The job's cgroup; nextflow needs a higher floor than other classes |
| Disk | `/work`, `/output` and `/var/lib/docker` are quota-backed; writes elsewhere in the writable rootfs remain a documented boundary |

Nextflow reads its available memory from the job's cgroup, so the budget is
already visible to the scheduler: a task requesting more than the job allows is
rejected with "requirement exceeds available memory" rather than being
OOM-killed mid-run. No separate budget needs to be injected.

FERRY sets `NXF_OPTS=-XX:MaxRAMPercentage=25.0` on the launcher. The Nextflow
JVM, the inner Docker daemon and every task container share one cgroup, so the
launcher is bounded to a quarter of the job's memory. This leaves the measured
600–700 MB runtime baseline and the task containers room to work. Do not unset
`NXF_OPTS`: without it the JVM may size its heap from guest RAM instead of the
job's cgroup.

The runtime itself costs roughly 600–700 MB before any task runs. A job whose
cap is below that fails before the pipeline starts.

## Authoring notes

- Task memory must fit the job's budget. Nextflow refuses to schedule a task
  that requests more than is available.
- `NXF_VER` and `NXF_OFFLINE` are set in the image. FERRY overrides `NXF_HOME`
  to `/work/.nxf` because execution uses a read-only rootfs; the launcher must
  not try to write its plugin cache into the image. Do not unset these.
- The pipeline's `manifest.nextflowVersion` must be satisfied by this
  environment's version.
