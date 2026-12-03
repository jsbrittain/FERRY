## Local Development

The Nextflow execution environment is FERRY's **workflow class**: the job
container hosts its own Docker daemon, and Nextflow spawns a container per
process inside it. That nested-daemon requirement is what makes local work
different from the other environments.

The image is defined by the Dockerfile in this directory. `scripts/bootstrap.sh`
builds it as `ferry/nextflow-25.10:25.10.9` during installation; you can build it
directly while iterating:

```sh
docker build -t ferry/nextflow-25.10:25.10.9 .
```

### Prerequisite: the Sysbox runtime

Nested Docker needs `sysbox-runc` registered with the host Docker. Without it the
inner daemon cannot start and the container exits with a dockerd error.

```sh
docker info --format '{{json .Runtimes}}' | grep -q sysbox-runc \
  || echo "Sysbox is not registered; run sudo ./scripts/setup-sysbox.sh"
```

Sysbox requires a Linux host or VM with a supported kernel. It is not available
on Docker Desktop for macOS — run against the Multipass VM (`make install`) or a
Linux machine. `./scripts/healthcheck.sh` verifies the runtime on a provisioned
platform.

### Run a workflow

```sh
docker run --rm -it \
  --runtime=sysbox-runc \
  -v "$(pwd)":/analysis:ro \
  -v "$(pwd)/data":/data:ro \
  -v "$(pwd)/work":/work \
  -v "$(pwd)/output":/output \
  ferry/nextflow-25.10:25.10.9 \
  nextflow run /analysis/main.nf -params-file /analysis/params/params.json
```

The image entrypoint starts `dockerd --iptables=false`, waits for it to become
ready, then runs the command you pass. Nextflow uses `/work` as both launch and
work directory; `/output` is where FERRY harvests results.

**Local runs may use the network.** A plain `docker run` lets Nextflow pull task
images while you iterate. FERRY executions have no network at all: task images
must be declared in `ferry.yml` and are preloaded into the execution image at
build time. That difference is deliberate — local iteration is not the governed
path.

### Declaring task images

`ferry.yml` at the bundle root lists every container the pipeline may use:

```yaml
images:
  - ubuntu:24.04
  - biocontainers/fastqc:v0.12.1
```

At build, FERRY starts this runtime under Sysbox, loads exactly those images into
the inner daemon, and commits the result. The preloaded set is the allowlist: an
undeclared image cannot be resolved during execution, and the build fails if the
pipeline resolves a container that is not declared.

Pinning by digest makes the build cache key a true content address; pinning by
tag is convenient but will not notice an upstream tag being repointed.

### Interactive shell

```sh
docker run --rm -it --runtime=sysbox-runc ferry/nextflow-25.10:25.10.9 /bin/bash
# inside the container:
dockerd --iptables=false &
docker info
```

### Expected paths

| Path | Purpose | Access |
|------|---------|--------|
| `/analysis` | Bundle source (workflow, `bin/`, `data/`, `params/`) | Read-only to the workflow |
| `/data` | Authorised data resources | Read-only |
| `/work` | Nextflow launch and work directory | Read-write |
| `/output` | Analysis results, harvested after the run | Read-write |

### Test with representative data

Download a representative dataset and place it in your local `data/` directory.
The container mounts `data/` at `/data` (read-only), matching the production data
path, so the same workflow runs locally and under governance.

### Running the acceptance test

The environment's contract is exercised by the Nextflow acceptance spec:

```sh
cd frontend
npx playwright test e2e/execution-environment-acceptance/nextflow-25.10.spec.ts
```

It requires a running platform on a host that can initialise Sysbox. GitHub-hosted
runners cannot initialise `sysbox-fs`, so CI excludes this spec by name; it runs
locally and on any capable host.
