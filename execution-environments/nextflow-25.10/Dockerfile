# Nextflow 25.10 execution environment for FERRY's workflow class.
#
# The Nextflow version is this directory's identity. A new version is a new
# environment directory (nextflow-26.xx), not an edit here: the image tag, the
# environment identifier and the build cache key all derive from it.
#
# Multi-arch by design. The upstream `nextflow/nextflow` image publishes
# linux/amd64 only, and FERRY's default guests (Multipass, OrbStack on Apple
# Silicon) are arm64. On amd64 backends the base can be swapped for
# `nextflow/nextflow:25.10.9` to drop the JDK install — see issue #40.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

# docker.io: the job runs its own daemon so Nextflow can spawn task containers.
# procps: Nextflow collects task metrics with `ps`.
RUN apt-get update && apt-get install -y --no-install-recommends \
        docker.io \
        openjdk-17-jre-headless \
        curl \
        ca-certificates \
        procps \
        bash \
        coreutils \
    && rm -rf /var/lib/apt/lists/*

# NXF_VER must be set at run time as well as build time: the launcher otherwise
# resolves "latest" and tries to download it, which cannot work without network.
ENV NXF_HOME=/opt/nxf \
    NXF_VER=25.10.9 \
    NXF_ANSI_LOG=false \
    NXF_OFFLINE=true

RUN curl -fsSL https://get.nextflow.io -o /usr/local/bin/nextflow \
    && chmod 0755 /usr/local/bin/nextflow \
    && nextflow -version

COPY entrypoint.sh /usr/local/bin/ferry-nextflow-entrypoint
RUN chmod 0755 /usr/local/bin/ferry-nextflow-entrypoint

# FERRY injects the bundle into /analysis and harvests /output; Nextflow uses
# /work as its launch directory. The workflow class runs as root inside the
# user namespace, so no ownership juggling is required.
RUN mkdir -p /analysis /data /work /output && chmod 0777 /output

# The entrypoint starts the inner daemon, then execs the FERRY-supplied command.
ENTRYPOINT ["/usr/local/bin/ferry-nextflow-entrypoint"]
