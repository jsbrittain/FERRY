ARG BASE_IMAGE
# Pinned: Nextflow's behaviour is not stable across major versions, and a
# floating "latest" would make approved images irreproducible. 25.x keeps
# bindings that pipelines declaring nextflowVersion >=23.04 rely on.
ARG NXF_VERSION=25.10.9
FROM ${BASE_IMAGE}

# ARGs declared before FROM are not in scope here; re-declare.
ARG NXF_VERSION

ENV DEBIAN_FRONTEND=noninteractive

# docker.io: the job runs its own daemon so Nextflow can spawn task containers.
# Java: Nextflow runtime. procps: Nextflow collects task metrics with `ps`.
RUN apt-get update && apt-get install -y --no-install-recommends \
        docker.io \
        openjdk-17-jre-headless \
        curl \
        ca-certificates \
        procps \
        bash \
        coreutils \
    && rm -rf /var/lib/apt/lists/*

# Bootstrap Nextflow once, at build time, so execution needs no network.
# NXF_VER must be set at run time too: the launcher otherwise resolves
# "latest" and tries to download it, which fails without network.
ENV NXF_HOME=/opt/nxf \
    NXF_VER=${NXF_VERSION} \
    NXF_ANSI_LOG=false \
    NXF_OFFLINE=true
RUN curl -fsSL https://get.nextflow.io -o /usr/local/bin/nextflow \
    && chmod +x /usr/local/bin/nextflow \
    && NXF_VER=${NXF_VERSION} nextflow -version

COPY entrypoint.sh /usr/local/bin/ferry-nextflow-entrypoint
RUN chmod 0755 /usr/local/bin/ferry-nextflow-entrypoint

# FERRY injects the bundle into /analysis and harvests /output; Nextflow uses
# /work as its launch directory. The workflow class runs as root inside the
# user namespace, so no ownership juggling is required.
RUN mkdir -p /analysis /data /work /output && chmod 0777 /output

# The entrypoint starts the inner daemon, then execs the FERRY-supplied command.
ENTRYPOINT ["/usr/local/bin/ferry-nextflow-entrypoint"]
