"""Real-Docker resource-limit enforcement tests.

These are deliberately separate from the default backend integration suite:
they need the Docker socket, which the backend service does not have. Run them
with ``make test-limits``, which starts a one-off backend container with the
socket mounted.

Each test uses a very small limit so the failure is deterministic and quick.
"""

from pathlib import Path

import docker
import pytest
from docker.errors import DockerException, ImageNotFound

from app.core.config import settings
from app.execution.docker import DockerExecutor

EXECUTION_IMAGE = "ferry/python-3.13:3.13.18"


@pytest.fixture(scope="module")
def docker_client():
    try:
        client = docker.from_env()
        client.ping()
    except DockerException as exc:  # pragma: no cover - environment failure
        pytest.fail(f"Docker is not reachable: {exc}")

    try:
        client.images.get(EXECUTION_IMAGE)
    except ImageNotFound:
        pytest.fail(
            f"Execution image {EXECUTION_IMAGE!r} is not available. "
            "Run 'make install' or 'scripts/bootstrap.sh' to build the "
            "execution environment images first."
        )
    return client


@pytest.fixture
def analysis_dir(tmp_path: Path) -> Path:
    path = tmp_path / "analysis"
    path.mkdir()
    (path / "run.txt").write_text("limit test\n")
    return path


def _run(
    client: docker.DockerClient,
    analysis_dir: Path,
    output_dir: Path,
    *,
    command: list[str],
    timeout: int = 60,
):
    return DockerExecutor(client=client).run(
        image=EXECUTION_IMAGE,
        analysis_dir=analysis_dir,
        command=command,
        mounts=[],
        output_dir=output_dir,
        timeout=timeout,
        env={},
    )


def test_limits_are_applied_to_the_container_cgroup(
    docker_client, analysis_dir, tmp_path, monkeypatch
):
    """The configured values reach the container's cgroup."""
    monkeypatch.setattr(settings, "execution_mem_limit", "64m")
    monkeypatch.setattr(settings, "execution_cpu_limit", 0.5)
    monkeypatch.setattr(settings, "execution_pids_limit", 32)

    output = tmp_path / "out"
    command = [
        "sh",
        "-c",
        (
            "for f in memory.max memory.swap.max cpu.max pids.max; do "
            'printf "%s=" "$f"; cat "/sys/fs/cgroup/$f"; '
            "done > /output/limits.txt"
        ),
    ]
    result = _run(docker_client, analysis_dir, output, command=command)

    assert result.exit_code == 0, result.stderr
    values: dict[str, str] = {}
    for line in (output / "limits.txt").read_text().splitlines():
        key, _, value = line.partition("=")
        values[key] = value.strip()

    assert values == {
        "memory.max": str(64 * 1024 * 1024),
        "memory.swap.max": "0",
        "cpu.max": "50000 100000",
        "pids.max": "32",
    }


def test_process_exceeding_memory_limit_bails(
    docker_client, analysis_dir, tmp_path, monkeypatch
):
    """An allocation beyond a small memory limit must not succeed."""
    monkeypatch.setattr(settings, "execution_mem_limit", "64m")

    output = tmp_path / "out"
    result = _run(
        docker_client,
        analysis_dir,
        output,
        command=["python3", "-c", "x = bytearray(512 * 1024 * 1024)"],
    )

    assert result.exit_code != 0, result.stdout
    assert result.exit_code == 137 or "MemoryError" in result.stderr


def test_process_exceeding_pid_limit_bails(
    docker_client, analysis_dir, tmp_path, monkeypatch
):
    """Forking beyond a small PID limit must fail rather than escape it."""
    monkeypatch.setattr(settings, "execution_pids_limit", 16)

    output = tmp_path / "out"
    script = """
import os
import sys
import time

pids = []
try:
    for _ in range(64):
        pid = os.fork()
        if pid == 0:
            time.sleep(30)
            os._exit(0)
        pids.append(pid)
except OSError:
    sys.exit(42)

for pid in pids:
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass
"""
    result = _run(
        docker_client,
        analysis_dir,
        output,
        command=["python3", "-c", script],
    )

    assert result.exit_code == 42, result.stderr
