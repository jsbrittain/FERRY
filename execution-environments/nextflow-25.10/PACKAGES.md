## Installed Packages

This environment provides the **workflow engine**, not analysis packages. A
pipeline's dependencies are the container images its processes declare, not
Python or Conda packages installed here.

### Base system

| Component | Version |
|-----------|---------|
| Ubuntu | 24.04 (`noble-20261120.1`) |
| Nextflow | 25.10.9 (`NXF_VER`; release distribution, installed from the v25.10.9 asset) |
| Java | OpenJDK 17 (headless) |
| Docker Engine (inner daemon) | from Ubuntu 24.04 `docker.io` |
| procps, bash, coreutils | from Ubuntu 24.04 |

The Ubuntu tag is a dated point release so the base cannot drift between
rebuilds. The JDK and Docker versions follow that base image's archive.

### What runs where

- The workflow itself (`main.nf`, `nextflow.config`, `bin/`, `params/`) runs in
  the job container.
- Each process runs in its own container, spawned by the inner Docker daemon.
- Task containers come from the image set declared in `ferry.yml`. FERRY preloads
  exactly that set at build time and execution has no network, so an undeclared
  image cannot be pulled. The preloaded set is the allowlist.

```yaml
images:
  - ubuntu:24.04
  - biocontainers/fastqc:v0.12.1
```

### Version policy

The Nextflow version is the environment's identity: a new version is a new
directory (`nextflow-26.xx`) with its own manifest and image tag, never an edit
to an existing environment. The image tag names the version
(`ferry/nextflow-25.10:25.10.9`), and the build cache key includes it, so
rebuilding a runtime always invalidates cached execution images.

`NXF_VER` and `NXF_OFFLINE` are set in the image. The launcher must not resolve
"latest", because execution has no network.

### Upstream note

This image builds from Ubuntu rather than `nextflow/nextflow` because that image
publishes `linux/amd64` only and FERRY's default guests are arm64 (see issue #40).
On amd64 backends the base can be swapped to drop the JDK install.
