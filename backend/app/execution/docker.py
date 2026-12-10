import io
import logging
import os
import shutil
import tarfile
import time
from collections.abc import Callable, Iterable
from pathlib import Path

import docker
from docker.errors import DockerException, ImageNotFound, NotFound
from docker.types import LogConfig

from app.core.config import settings
from app.execution.base import CancelledError, ExecutionResult, Executor
from app.execution.platform_policy import qemu_assets
from app.execution.util import parse_exit_code, read_capped_stream, truncation_note

logger = logging.getLogger("execution.docker")

NONROOT_USER = "nobody"
WORKDIR = "/work"
ANALYSIS_TARGET = "/analysis"
OUTPUT_TARGET = "/output"
MAX_EXTRACT_SIZE = settings.max_output_size_mb * 1024 * 1024
MAX_OUTPUT_MEMBERS = 100_000
MAX_CAPTURED_LOG_BYTES = 1024 * 1024
EXECUTION_LOG_CONFIG = LogConfig(
    type="json-file",
    config={"max-size": "10m", "max-file": "3"},
)


class _ChunkReader:
    """File-like adapter over a Docker chunk generator.

    ``container.get_archive`` yields chunks rather than returning a seekable
    file. ``tarfile`` in stream mode only needs ``read``, so this adapter
    avoids buffering the whole archive in memory.
    """

    def __init__(self, chunks: Iterable[bytes]):
        self._chunks = iter(chunks)
        self._buffer = b""
        self._closed = False

    def read(self, size: int = -1) -> bytes:
        if self._closed:
            return b""
        if size < 0:
            parts = [self._buffer, *self._chunks]
            self._buffer = b""
            return b"".join(bytes(part) for part in parts)

        while len(self._buffer) < size:
            try:
                chunk = next(self._chunks)
            except StopIteration:
                break
            self._buffer += bytes(chunk)

        result = self._buffer[:size]
        self._buffer = self._buffer[size:]
        return result

    def close(self) -> None:
        self._closed = True
        close = getattr(self._chunks, "close", None)
        if callable(close):
            close()


class DockerExecutor(Executor):
    def __init__(
        self,
        client: docker.DockerClient | None = None,
        mount_remap: dict[str, str] | None = None,
    ):
        self._client = client or docker.from_env()
        self._mount_remap = mount_remap or {}

    def _remap_source(self, source: str) -> str:
        for prefix, replacement in self._mount_remap.items():
            if source.startswith(prefix):
                return replacement + source[len(prefix) :]
        return source

    POLL_INTERVAL = 5

    def run(
        self,
        *,
        image: str,
        analysis_dir: Path,
        command: list[str],
        mounts: list[tuple[str, str, bool]],
        output_dir: Path,
        timeout: int,
        env: dict[str, str],
        network_enabled: bool = False,
        cancel_check: Callable[[], bool] | None = None,
        runtime: str | None = None,
        user: str | None = None,
        pids_limit: int | None = None,
        scratch_dir: Path | None = None,
        group_id: int | None = None,
        workflow: bool = False,
        emulation_platform: str | None = None,
    ) -> ExecutionResult:
        try:
            self._client.images.get(image)
        except ImageNotFound:
            self._client.images.pull(image)

        volume_bindings = {}
        for source, target, read_only in mounts:
            mode = "ro" if read_only else "rw"
            volume_bindings[self._remap_source(source)] = {"bind": target, "mode": mode}

        environment = dict(env)
        if emulation_platform and workflow:
            assets = qemu_assets(emulation_platform)
            # These are paths on the Docker host, not necessarily paths visible
            # inside this worker container. The daemon resolves bind sources.
            volume_bindings[assets.binary] = {
                "bind": f"/opt/ferry/emulation/{Path(assets.binary).name}",
                "mode": "ro",
            }
            volume_bindings[assets.binfmt_dir] = {
                "bind": "/opt/ferry/emulation/qemu-binfmt",
                "mode": "ro",
            }
            volume_bindings[assets.binfmt_config] = {
                "bind": "/opt/ferry/emulation/qemu.conf",
                "mode": "ro",
            }
            environment["FERRY_EMULATION_PLATFORM"] = emulation_platform
            environment["FERRY_QEMU_HANDLER"] = assets.handler

        scratch_root = Path(scratch_dir) if scratch_dir is not None else None
        bind_rootfs = scratch_root is not None
        tmpfs = {"/tmp": "mode=1777", "/run": "mode=1777"}
        if scratch_root is not None:
            # The host provisioner creates these with the job's group and mode
            # 0770. The worker is not in that group, so it cannot create them
            # itself — a missing directory means the provisioner is out of date.
            work_dir = scratch_root / "work"
            scratch_output = scratch_root / "output"
            for directory in (work_dir, scratch_output):
                if not directory.is_dir():
                    raise RuntimeError(
                        f"scratch directory {directory} is missing; the host "
                        "scratch provisioner creates it (restart it with "
                        "scripts/setup-storage.sh)"
                    )
            volume_bindings[str(analysis_dir.resolve())] = {
                "bind": ANALYSIS_TARGET,
                "mode": "ro",
            }
            volume_bindings[str(work_dir.resolve())] = {"bind": WORKDIR, "mode": "rw"}
            volume_bindings[str(scratch_output.resolve())] = {
                "bind": OUTPUT_TARGET,
                "mode": "rw",
            }
            if workflow:
                docker_data = scratch_root / "docker"
                if not docker_data.is_dir():
                    raise RuntimeError(
                        f"scratch directory {docker_data} is missing; the host "
                        "scratch provisioner creates it (restart it with "
                        "scripts/setup-storage.sh)"
                    )
                volume_bindings[str(docker_data.resolve())] = {
                    "bind": "/var/lib/docker",
                    "mode": "rw",
                }
        # NOTE: read_only=True applies whenever the bundle is bind-mounted, and
        # is deliberately skipped otherwise.
        #
        # Docker Engine rejects all put_archive() calls when ReadonlyRootfs
        # is enabled, regardless of target path or tmpfs status. The trusted
        # worker injects the analysis bundle via put_archive() before the
        # container starts, so a container without a bind-mounted bundle must
        # keep a writable rootfs. When job scratch is available the bundle is
        # bind-mounted instead, and no injection is needed.
        #
        # The workflow class previously kept a writable rootfs because Sysbox's
        # inner Docker daemon needs to create its cgroup. Sysbox refuses that on
        # a read-only rootfs unless sysbox-mgr runs with --relaxed-read-only,
        # which re-enables writes to the kernel-owned paths Sysbox manages while
        # keeping the container's own filesystem read-only.
        # scripts/setup-sysbox.sh provisions that flag; healthcheck.sh reports
        # when it is missing.
        #
        # The workflow execution class overrides `user` and `runtime` (root
        # inside a user namespace, sysbox-runc) so its inner Docker daemon can
        # run. See app.execution.profiles.
        create_kwargs = {}
        if runtime:
            create_kwargs["runtime"] = runtime
        if group_id is not None:
            # The job's scratch is group-owned; this is how the container gets
            # access without world permissions.
            create_kwargs["group_add"] = [str(group_id)]

        container = self._client.containers.create(
            image,
            command=command,
            network_disabled=not network_enabled,
            working_dir=WORKDIR,
            user=user or NONROOT_USER,
            volumes=volume_bindings,
            environment=environment,
            cap_drop=["ALL"],
            # Always keep ephemeral paths in tmpfs. Both execution classes use a
            # read-only rootfs; the workflow class relies on sysbox-mgr's
            # --relaxed-read-only to keep its inner daemon's cgroup writable.
            tmpfs=tmpfs,
            read_only=bind_rootfs,
            security_opt=["no-new-privileges:true"],
            mem_limit=settings.execution_mem_limit,
            # Keep the memory limit hard: without this, Docker can allow the
            # container to use swap in addition to its memory quota.
            memswap_limit=settings.execution_mem_limit,
            nano_cpus=int(settings.execution_cpu_limit * 1e9),
            pids_limit=pids_limit or settings.execution_pids_limit,
            # Docker's default json-file driver has no size ceiling. A chatty
            # job would otherwise fill the guest disk during the run.
            log_config=EXECUTION_LOG_CONFIG,
            **create_kwargs,
        )

        try:
            if not bind_rootfs:
                self._put_directory(container, analysis_dir, ANALYSIS_TARGET)
            container.start()

            try:
                exit_code = self._poll_container(container, timeout, cancel_check)
            except (TimeoutError, CancelledError):
                self._stop_container(container)
                raise

            stdout = self._capture_log(container, stdout=True)
            stderr = self._capture_log(container, stdout=False)
            self._extract_output(container, output_dir)

            return ExecutionResult(
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
            )
        finally:
            # Every container created here is owned by this call, including
            # when injection, start, polling, log capture or harvest fails.
            self._remove_container(container)

    @staticmethod
    def _poll_container(
        container: docker.models.containers.Container,
        timeout: int,
        cancel_check: Callable[[], bool] | None = None,
    ) -> int:
        start = time.monotonic()
        while True:
            elapsed = time.monotonic() - start
            if elapsed >= timeout:
                raise TimeoutError(f"Execution timed out after {timeout} seconds")

            container.reload()

            if container.status == "exited":
                wait_result = container.wait(timeout=30)
                return parse_exit_code(wait_result)

            if cancel_check is not None and cancel_check():
                raise CancelledError("Execution cancelled administratively")

            time.sleep(DockerExecutor.POLL_INTERVAL)

    @staticmethod
    def _capture_log(container, *, stdout: bool) -> str:
        text, truncated = read_capped_stream(
            container.logs(stream=True, stdout=stdout, stderr=not stdout),
            MAX_CAPTURED_LOG_BYTES,
        )
        if not truncated:
            return text
        label = "stdout" if stdout else "stderr"
        note = truncation_note(label, MAX_CAPTURED_LOG_BYTES)
        return f"{text.rstrip()}\n{note}\n" if text else f"{note}\n"

    @staticmethod
    def _stop_container(container) -> None:
        try:
            container.stop()
        except DockerException:
            # Removal below is force-based; a failed graceful stop must not
            # mask the timeout or cancellation that caused it.
            logger.warning("could not stop execution container", exc_info=True)

    @staticmethod
    def _remove_container(container) -> None:
        try:
            container.remove(force=True)
        except NotFound:
            return
        except DockerException:
            # A successful analysis is still valid even if cleanup failed.
            # Stage 1 GC will reclaim the container if it is left behind.
            logger.warning("could not remove execution container", exc_info=True)

    def _put_directory(self, container, source_dir: Path, target: str) -> None:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            for item in source_dir.iterdir():
                if item.is_symlink():
                    raise ValueError(
                        f"Symlink not allowed in analysis bundle: {item.name}"
                    )
                tar.add(str(item), arcname=item.name)
        buf.seek(0)
        container.put_archive(target, buf)

    def _put_file(self, container, source_path: Path, target_dir: str) -> None:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            tar.add(str(source_path), arcname=source_path.name)
        buf.seek(0)
        container.put_archive(target_dir, buf)

    def _put_single_file_content(
        self, container, content: str, target_path: str
    ) -> None:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo(name=os.path.basename(target_path))
            data = content.encode()
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        buf.seek(0)
        container.put_archive(os.path.dirname(target_path), buf)

    def _extract_output(self, container, output_dir: Path) -> None:
        archive, _ = container.get_archive(OUTPUT_TARGET)
        self._extract_archive(archive, output_dir)

    def _extract_archive(self, chunks: Iterable[bytes], output_dir: Path) -> None:
        """Validate and extract a Docker output archive.

        Extraction is streamed into a staging directory and promoted only on
        success. A failed archive leaves neither partial output nor a
        half-populated output directory behind.
        """
        staging = output_dir.parent / f".{output_dir.name}.partial"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        reader = _ChunkReader(chunks)
        root = staging.resolve()
        output_root = OUTPUT_TARGET.strip("/")
        prefix = output_root + "/"
        total_size = 0
        member_count = 0

        try:
            with tarfile.open(fileobj=reader, mode="r|") as tar:
                for member in tar:
                    name = (
                        member.name[len(prefix) :]
                        if member.name.startswith(prefix)
                        else member.name
                    )
                    while name.startswith("./"):
                        name = name[2:]
                    if not name or name == "." or name == output_root:
                        continue

                    member_count += 1
                    if member_count > MAX_OUTPUT_MEMBERS:
                        raise ValueError(
                            "Output archive exceeds maximum member count of "
                            f"{MAX_OUTPUT_MEMBERS}"
                        )

                    resolved = (staging / name).resolve()
                    if not resolved.is_relative_to(root):
                        raise ValueError(
                            f"Path traversal in output archive: {member.name}"
                        )
                    if member.issym() or member.islnk():
                        raise ValueError(f"Symlink in output archive: {member.name}")
                    if not (member.isfile() or member.isdir()):
                        raise ValueError(
                            f"Unsupported entry type in output archive: {member.name}"
                        )

                    if member.isfile():
                        total_size += member.size
                        if total_size > MAX_EXTRACT_SIZE:
                            raise ValueError(
                                "Output archive exceeds maximum size of "
                                f"{MAX_EXTRACT_SIZE} bytes"
                            )

                    # The managed user is the only owner; never let archive
                    # metadata choose permissions or ownership.
                    member.name = name
                    member.mode &= 0o777
                    member.uid = os.getuid()
                    member.gid = os.getgid()
                    member.uname = ""
                    member.gname = ""
                    tar.extract(member, path=str(staging))

            if output_dir.exists():
                shutil.rmtree(output_dir)
            staging.rename(output_dir)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        finally:
            reader.close()
