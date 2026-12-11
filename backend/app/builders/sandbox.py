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


def container_run_kwargs(
    policy: BuildPolicy | None = None,
    *,
    client: docker.DockerClient | None = None,
) -> dict:
    """Keyword arguments for ``client.containers.run`` on a build container.

    Docker rejects a CPU limit above the daemon's available CPUs, so the
    policy's limit is capped when the client can report them. Memory limits
    are not capped: Docker accepts a limit above host RAM.
    """
    policy = policy or resolve_build_policy()
    kwargs: dict = {}
    if policy.network_mode:
        kwargs["network_mode"] = policy.network_mode
    if policy.mem_limit:
        kwargs["mem_limit"] = policy.mem_limit
    if policy.nano_cpus:
        nano_cpus = policy.nano_cpus
        if client is not None:
            try:
                available = int((client.info() or {}).get("NCPU") or 0)
            except Exception:  # pragma: no cover - daemon race
                available = 0
            if available > 0:
                nano_cpus = min(nano_cpus, available * 1_000_000_000)
        kwargs["nano_cpus"] = nano_cpus
    if policy.pids_limit:
        kwargs["pids_limit"] = policy.pids_limit
    return kwargs


# How to read the installed package set from a built image. The resolver runs
# inside the image, with no network and no capabilities, and is recorded on the
# ExecutionImage so a reviewer can see what was actually installed.
_RESOLVERS: dict[str, tuple[str, str]] = {
    "python": ("pip-freeze", "python -m pip freeze"),
    "conda": ("conda-explicit", "micromamba list --explicit"),
}


def capture_resolved_dependencies(
    client: docker.DockerClient,
    image: str,
    *,
    builder_type: str,
    policy: BuildPolicy | None = None,
) -> dict:
    """Run the built image once to record its resolved package set.

    The probe has no network and drops all capabilities; it only reads what the
    image already contains. A failure is recorded rather than raised: the image
    is still usable, but the approval is weaker without a resolved set.
    """
    resolver = _RESOLVERS.get(builder_type)
    if resolver is None:
        return {
            "format": "unavailable",
            "entries": [],
            "error": f"no resolver for builder '{builder_type}'",
        }
    fmt, command = resolver
    policy = policy or resolve_build_policy()
    kwargs = container_run_kwargs(policy, client=client)
    # Provenance capture never needs the build network.
    kwargs["network_mode"] = "none"
    container = None
    try:
        container = client.containers.create(
            image,
            command=["/bin/sh", "-c", command],
            entrypoint=[],
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            detach=True,
            **kwargs,
        )
        container.start()
        status = container.wait(timeout=120)
        stdout = container.logs(stdout=True, stderr=False).decode("utf-8", "replace")
        stderr = container.logs(stdout=False, stderr=True).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 - recorded on the image
        return {"format": fmt, "entries": [], "error": str(exc)[:500]}
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except Exception:  # pragma: no cover - best effort
                pass

    if status.get("StatusCode", 1) != 0:
        return {
            "format": fmt,
            "entries": [],
            "error": (stderr or stdout).strip()[:500],
        }
    entries = [line.strip() for line in stdout.splitlines() if line.strip()]
    return {"format": fmt, "entries": entries}


__all__ = [
    "BuildPolicy",
    "capture_resolved_dependencies",
    "container_run_kwargs",
    "docker_client",
    "dockerfile_build_kwargs",
    "resolve_build_policy",
]
