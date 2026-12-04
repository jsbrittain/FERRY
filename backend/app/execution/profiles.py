"""Execution profiles: how each execution class is sandboxed.

The Execution Environment's ``runtime`` selects a profile. This is the single
place where the per-class contract is expressed; the executor receives the
resolved values and stays domain-agnostic.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.config import settings

STANDARD_PROFILE_NAME = "standard"
WORKFLOW_PROFILE_NAME = "workflow"


@dataclass(frozen=True)
class ExecutionProfile:
    """Sandbox parameters for one class of execution."""

    name: str
    # Container runtime. None leaves the daemon default (runc).
    runtime: str | None = None
    # Container user. None leaves the executor default (non-root).
    user: str | None = None
    # Process limit. None leaves the executor default.
    pids_limit: int | None = None
    # Whether the class needs a private Docker data root in job scratch.
    workflow: bool = False


STANDARD = ExecutionProfile(name=STANDARD_PROFILE_NAME)


def profile_for(runtime: str) -> ExecutionProfile:
    """Resolve the execution profile from an environment's runtime.

    ``nextflow*`` runtimes are the workflow class: a Sysbox container that hosts
    its own Docker daemon so Nextflow can spawn nested task containers. Root
    there is root *inside the user namespace only* — the container remains
    unprivileged on the host, and the job keeps no Docker socket.
    """
    if runtime.startswith("nextflow"):
        return ExecutionProfile(
            name=WORKFLOW_PROFILE_NAME,
            runtime="sysbox-runc",
            user="root",
            pids_limit=settings.execution_workflow_pids_limit,
            workflow=True,
        )
    return STANDARD
