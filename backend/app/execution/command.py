"""Command construction for an analysis bundle entrypoint.

FERRY runs one command inside the execution container. Most interpreters are
"executable + path + args"; Nextflow is a subcommand plus an optional params
file, so the shape is centralised here rather than duplicated at the call sites.
"""

from __future__ import annotations

import shlex
from pathlib import Path

from app.schemas.analysis_bundle import Interpreter

ANALYSIS_ROOT = "/analysis"

# Conventional location of a Nextflow params file inside a bundle.
NEXTFLOW_PARAMS_RELPATH = "params/ferry.yml"


def bundle_params_file(analysis_dir: Path) -> str | None:
    """Container path of a Nextflow params file, if the bundle provides one.

    ``analysis_dir`` is the bundle's location on the worker (before it is
    injected into the container); the returned path is the in-container path.
    """
    if (analysis_dir / NEXTFLOW_PARAMS_RELPATH).is_file():
        return f"{ANALYSIS_ROOT}/{NEXTFLOW_PARAMS_RELPATH}"
    return None


# The Nextflow launcher is a JVM, and by default it may size its heap from the
# guest rather than the job's cgroup. The task containers, dockerd and the JVM
# all share one cgroup, so the launcher must not claim the whole budget. A
# quarter leaves the measured ~700 MB runtime baseline and the task containers
# room to work.
NEXTFLOW_HEAP_OPTION = "-XX:MaxRAMPercentage=25.0"


def container_env(interpreter: Interpreter) -> dict[str, str]:
    """Environment for the execution container.

    Nextflow needs a writable HOME (it writes session and history files there).
    FERRY supplies NXF_HOME so the read-only rootfs can stay read-only, and
    NXF_OPTS because the correct heap bound depends on the job's memory limit.
    The runtime image supplies NXF_OFFLINE and NXF_ANSI_LOG.
    """
    if interpreter is Interpreter.NEXTFLOW:
        # The rootfs is read-only for quota-enforced execution. Nextflow creates
        # its plugin and cache directories under NXF_HOME, so keep it on the
        # writable scratch volume rather than the image's /opt/nxf.
        return {
            "HOME": "/work",
            "NXF_HOME": "/work/.nxf",
            "NXF_OPTS": NEXTFLOW_HEAP_OPTION,
        }
    return {}


def build_check_command(
    *,
    interpreter: Interpreter,
    entrypoint: str,
    params_file: str | None = None,
) -> list[str]:
    """Static check for an assembled bundle.

    These checks must not execute the analysis: they establish that the bundle
    is well formed, not that it produces results.
    """
    target = f"{ANALYSIS_ROOT}/{entrypoint}" if entrypoint else ANALYSIS_ROOT

    if interpreter is Interpreter.NEXTFLOW:
        command = ["nextflow", "inspect", target, "-format", "json"]
        if params_file:
            command += ["-params-file", params_file]
        return command
    if interpreter is Interpreter.PYTHON:
        # compile() rather than py_compile: the bundle is read-only to the
        # container user, so no __pycache__ can be written next to the source.
        return ["python", "-c", f"compile(open({target!r}).read(), {target!r}, 'exec')"]
    if interpreter is Interpreter.SHELL:
        return ["bash", "-n", target]
    if interpreter is Interpreter.R:
        return ["Rscript", "-e", f"parse(file='{target}')"]
    raise ValueError(f"No static check defined for interpreter: {interpreter.value}")


def build_command(
    *,
    interpreter: Interpreter,
    entrypoint: str,
    arguments: str | None = None,
    params_file: str | None = None,
) -> list[str]:
    """Return the argv FERRY should run for this bundle.

    ``params_file`` is a path inside the execution container. It is only used
    by the Nextflow interpreter, where bundle parameters are supplied through a
    Nextflow params file rather than as command-line flags.
    """
    extra = shlex.split(arguments) if arguments else []
    target = f"{ANALYSIS_ROOT}/{entrypoint}" if entrypoint else ANALYSIS_ROOT

    if interpreter is Interpreter.NEXTFLOW:
        command = ["nextflow", "run", target]
        if params_file:
            command += ["-params-file", params_file]
        return command + extra

    return [interpreter.executable, target, *extra]
