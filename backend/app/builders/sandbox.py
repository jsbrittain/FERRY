"""Build sandbox policy and helpers.

A build is a transformation, not a data-access act, but it still runs
untrusted code: dependency install hooks and custom Dockerfiles execute inside
the build. This module centralises *where* and *how* that happens so the
builders share one policy instead of each calling ``docker.from_env()``.

Two sandbox mechanisms exist today:

* the host daemon (``docker build``) for Python and Conda bundles;
* a Sysbox container hosting an inner daemon for Nextflow bundles, which pulls
  task images and commits the result.

Both consume the same :class:`BuildPolicy`. The policy does not make a shared
host daemon safe: the build still shares the host kernel. It makes the build's
environment explicit and auditable, and lets an operator point builds at a
dedicated or restricted daemon. A separate build host remains the only full
mitigation for kernel exposure.

The headroom guard measures the worker's filesystem. A build sent to a remote
daemon consumes that host's disk instead, so it must be monitored there.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import docker

from app.core.config import settings


@dataclass(frozen=True)
class BuildPolicy:
    """The environment a build is allowed to run in."""

    docker_host: str = ""
    network_mode: str = "bridge"
    mem_limit: str | None = None
    nano_cpus: int | None = None
    pids_limit: int | None = None
    headroom_check: bool = True

    def describe(self) -> dict:
        """Serialisable provenance recorded on the BuildRequest."""
        return asdict(self)


def resolve_build_policy() -> BuildPolicy:
    """Read the build policy from application settings."""
    return BuildPolicy(
        docker_host=settings.build_docker_host,
        network_mode=settings.build_network_mode or "bridge",
        mem_limit=settings.build_mem_limit or None,
        nano_cpus=(
            int(settings.build_cpu_limit * 1e9)
            if settings.build_cpu_limit > 0
            else None
        ),
        pids_limit=settings.build_pids_limit or None,
        headroom_check=settings.build_headroom_check,
    )


def docker_client(
    policy: BuildPolicy | None = None, *, timeout: int | None = None
) -> docker.DockerClient:
    """Return a client for the daemon the policy selects."""
    policy = policy or resolve_build_policy()
    kwargs: dict = {}
    if timeout is not None:
        kwargs["timeout"] = timeout
    if policy.docker_host:
        return docker.DockerClient(base_url=policy.docker_host, **kwargs)
    return docker.from_env(**kwargs)


def dockerfile_build_kwargs(policy: BuildPolicy | None = None) -> dict:
    """Keyword arguments for ``client.images.build``.

    The Docker SDK does not expose build-container memory/CPU limits, so only
    the network policy is applied here. Container-based builds (Nextflow) apply
    the resource limits in :func:`container_run_kwargs`.
    """
    policy = policy or resolve_build_policy()
    kwargs: dict = {}
    if policy.network_mode:
        kwargs["network_mode"] = policy.network_mode
    return kwargs


def container_run_kwargs(policy: BuildPolicy | None = None) -> dict:
    """Keyword arguments for ``client.containers.run`` on a build container."""
    policy = policy or resolve_build_policy()
    kwargs: dict = {}
    if policy.network_mode:
        kwargs["network_mode"] = policy.network_mode
    if policy.mem_limit:
        kwargs["mem_limit"] = policy.mem_limit
    if policy.nano_cpus:
        kwargs["nano_cpus"] = policy.nano_cpus
    if policy.pids_limit:
        kwargs["pids_limit"] = policy.pids_limit
    return kwargs


__all__ = [
    "BuildPolicy",
    "container_run_kwargs",
    "docker_client",
    "dockerfile_build_kwargs",
    "resolve_build_policy",
]
