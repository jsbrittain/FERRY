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
#
# The Ubuntu tag is a dated point release: the patch level is pinned so a
# rebuild cannot silently change the JDK or Docker versions underneath it.
FROM ubuntu:noble-20261120.1@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391

ENV DEBIAN_FRONTEND=noninteractive

# docker.io: the job runs its own daemon so Nextflow can spawn task containers.
# procps: Nextflow collects task metrics with `ps`.
# These follow the Ubuntu archive as of the base image above; the image tag in
# manifest.yaml names the Nextflow version, which is what changes behaviour.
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

# Install the pinned distribution from the release rather than the floating
# get.nextflow.io bootstrap. The version check makes a mismatched asset a build
# failure instead of a silently different engine.
ARG NXF_VERSION=25.10.9
RUN curl -fsSL \
        "https://github.com/nextflow-io/nextflow/releases/download/v${NXF_VERSION}/nextflow-${NXF_VERSION}-dist" \
        -o /usr/local/bin/nextflow \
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
