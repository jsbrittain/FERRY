import io
import tarfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from docker.errors import DockerException

from app.execution import docker as docker_module
from app.execution.docker import DockerExecutor
from app.execution.util import parse_exit_code, read_capped_stream


def _tar_bytes(entries: list[tuple[str, str]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, content in entries:
            data = content.encode()
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _executor():
    client = MagicMock()
    client.images.get.return_value = MagicMock()
    container = MagicMock()
    container.status = "exited"
    container.wait.return_value = 0
    container.logs.return_value = b""
    client.containers.create.return_value = container
    return DockerExecutor(client=client), client, container


def _run(executor: DockerExecutor, output_dir: Path):
    return executor.run(
        image="test:latest",
        analysis_dir=Path("/tmp"),
        command=["python", "run.py"],
        mounts=[],
        output_dir=output_dir,
        timeout=60,
        env={},
    )


class TestParseExitCode:
    def test_legacy_int(self):
        assert parse_exit_code(0) == 0
        assert parse_exit_code(1) == 1
        assert parse_exit_code(42) == 42

    def test_dict(self):
        assert parse_exit_code({"StatusCode": 0}) == 0
        assert parse_exit_code({"StatusCode": 1}) == 1
        assert parse_exit_code({"StatusCode": 42}) == 42

    def test_dict_missing_key(self):
        with pytest.raises(RuntimeError, match="without integer StatusCode"):
            parse_exit_code({})

    def test_dict_non_int_value(self):
        with pytest.raises(RuntimeError, match="without integer StatusCode"):
            parse_exit_code({"StatusCode": "oops"})

    def test_none(self):
        with pytest.raises(RuntimeError, match="Unexpected container wait result type"):
            parse_exit_code(None)

    def test_list(self):
        with pytest.raises(RuntimeError, match="Unexpected container wait result type"):
            parse_exit_code([0])


@patch("app.execution.docker.docker")
class TestDockerExecutorHardening:
    def test_container_created_with_security_options(self, mock_docker):
        mock_client = MagicMock()
        mock_docker.from_env.return_value = mock_client
        mock_client.images.get.return_value = MagicMock()
        mock_container = MagicMock()
        mock_container.status = "exited"
        mock_client.containers.create.return_value = mock_container
        mock_container.wait.return_value = 0
        mock_container.logs.return_value = b""
        mock_container.get_archive.return_value = ([], None)

        executor = DockerExecutor(client=mock_client)
        with (
            patch.object(executor, "_put_directory"),
            patch.object(executor, "_extract_output"),
        ):
            executor.run(
                image="test:latest",
                analysis_dir=__import__("pathlib").Path("/tmp"),
                command=["python", "run.py"],
                mounts=[],
                output_dir=__import__("pathlib").Path("/tmp/out"),
                timeout=60,
                env={},
            )

        kwargs = mock_client.containers.create.call_args.kwargs
        assert kwargs.get("cap_drop") == ["ALL"]
        assert (
            kwargs.get("read_only") is not True
        )  # intentionally not set (see docker.py note)
        assert kwargs.get("security_opt") == ["no-new-privileges:true"]
        assert "tmpfs" in kwargs
        assert "/tmp" in kwargs["tmpfs"]
        assert "/output" not in kwargs["tmpfs"]
        assert kwargs.get("network_disabled") is True

    def test_container_created_with_resource_limits(self, mock_docker):
        mock_client = MagicMock()
        mock_docker.from_env.return_value = mock_client
        mock_client.images.get.return_value = MagicMock()
        mock_container = MagicMock()
        mock_container.status = "exited"
        mock_client.containers.create.return_value = mock_container
        mock_container.wait.return_value = 0
        mock_container.logs.return_value = b""
        mock_container.get_archive.return_value = ([], None)

        executor = DockerExecutor(client=mock_client)
        with (
            patch.object(executor, "_put_directory"),
            patch.object(executor, "_extract_output"),
        ):
            executor.run(
                image="test:latest",
                analysis_dir=__import__("pathlib").Path("/tmp"),
                command=["python", "run.py"],
                mounts=[],
                output_dir=__import__("pathlib").Path("/tmp/out"),
                timeout=60,
                env={},
            )

        kwargs = mock_client.containers.create.call_args.kwargs
        assert "mem_limit" in kwargs
        assert "memswap_limit" in kwargs
        assert kwargs["memswap_limit"] == kwargs["mem_limit"]
        assert "nano_cpus" in kwargs
        assert "pids_limit" in kwargs

    def test_container_runs_as_nonroot(self, mock_docker):
        mock_client = MagicMock()
        mock_docker.from_env.return_value = mock_client
        mock_client.images.get.return_value = MagicMock()
        mock_container = MagicMock()
        mock_container.status = "exited"
        mock_client.containers.create.return_value = mock_container
        mock_container.wait.return_value = 0
        mock_container.logs.return_value = b""
        mock_container.get_archive.return_value = ([], None)

        executor = DockerExecutor(client=mock_client)
        with (
            patch.object(executor, "_put_directory"),
            patch.object(executor, "_extract_output"),
        ):
            executor.run(
                image="test:latest",
                analysis_dir=__import__("pathlib").Path("/tmp"),
                command=["python", "run.py"],
                mounts=[],
                output_dir=__import__("pathlib").Path("/tmp/out"),
                timeout=60,
                env={},
            )

        kwargs = mock_client.containers.create.call_args.kwargs
        assert kwargs.get("user") == "nobody"
        assert kwargs.get("network_disabled") is True

    def test_data_mounts_are_read_only(self, mock_docker):
        mock_client = MagicMock()
        mock_docker.from_env.return_value = mock_client
        mock_client.images.get.return_value = MagicMock()
        mock_container = MagicMock()
        mock_container.status = "exited"
        mock_client.containers.create.return_value = mock_container
        mock_container.wait.return_value = 0
        mock_container.logs.return_value = b""
        mock_container.get_archive.return_value = ([], None)

        executor = DockerExecutor(client=mock_client)
        with (
            patch.object(executor, "_put_directory"),
            patch.object(executor, "_extract_output"),
        ):
            executor.run(
                image="test:latest",
                analysis_dir=__import__("pathlib").Path("/tmp"),
                command=["python", "run.py"],
                mounts=[("/data/source.csv", "/data/target.csv", True)],
                output_dir=__import__("pathlib").Path("/tmp/out"),
                timeout=60,
                env={},
            )

        volumes = mock_client.containers.create.call_args.kwargs["volumes"]
        assert "/data/source.csv" in volumes
        assert volumes["/data/source.csv"]["mode"] == "ro"


class TestEmulationMounts:
    def _assets(self, tmp_path: Path, monkeypatch):
        from app.core.config import settings

        binary = tmp_path / "qemu-x86_64-static"
        binary.write_bytes(b"qemu")
        binfmt_dir = tmp_path / "qemu-binfmt"
        binfmt_dir.mkdir()
        config = tmp_path / "qemu.conf"
        config.write_text(":qemu-x86_64:M::...")
        monkeypatch.setattr(settings, "execution_emulation_qemu_binary", str(binary))
        monkeypatch.setattr(settings, "execution_emulation_binfmt_dir", str(binfmt_dir))
        monkeypatch.setattr(settings, "execution_emulation_binfmt_config", str(config))
        return binary, binfmt_dir, config

    def test_workflow_emulation_mounts_qemu_assets(self, tmp_path, monkeypatch):
        self._assets(tmp_path, monkeypatch)
        for name in ("work", "output", "docker"):
            (tmp_path / "scratch" / name).mkdir(parents=True, exist_ok=True)
        executor, client, _ = _executor()
        with (
            patch.object(executor, "_put_directory"),
            patch.object(executor, "_extract_output"),
        ):
            executor.run(
                image="test:latest",
                analysis_dir=tmp_path,
                command=["python", "run.py"],
                mounts=[],
                output_dir=tmp_path / "out",
                timeout=60,
                env={},
                runtime="sysbox-runc",
                user="root",
                scratch_dir=tmp_path / "scratch",
                workflow=True,
                emulation_platform="linux/amd64",
            )

        kwargs = client.containers.create.call_args.kwargs
        volumes = kwargs["volumes"]
        assert any(
            volume["bind"] == "/opt/ferry/emulation/qemu-x86_64-static"
            for volume in volumes.values()
        )
        assert any(
            volume["bind"] == "/opt/ferry/emulation/qemu-binfmt"
            for volume in volumes.values()
        )
        assert any(
            volume["bind"] == "/opt/ferry/emulation/qemu.conf"
            for volume in volumes.values()
        )
        assert kwargs["environment"]["FERRY_EMULATION_PLATFORM"] == "linux/amd64"
        assert kwargs["environment"]["FERRY_QEMU_HANDLER"] == "qemu-x86_64"

    def test_standard_execution_does_not_mount_qemu_assets(self, tmp_path):
        executor, client, _ = _executor()
        with (
            patch.object(executor, "_put_directory"),
            patch.object(executor, "_extract_output"),
        ):
            executor.run(
                image="test:latest",
                analysis_dir=tmp_path,
                command=["python", "run.py"],
                mounts=[],
                output_dir=tmp_path / "out",
                timeout=60,
                env={},
                emulation_platform="linux/amd64",
            )

        volumes = client.containers.create.call_args.kwargs["volumes"]
        assert not any(
            volume["bind"].startswith("/opt/ferry/emulation/")
            for volume in volumes.values()
        )


class TestCappedStream:
    def test_returns_full_text_under_limit(self):
        text, truncated = read_capped_stream(iter([b"hello ", b"world"]), 100)
        assert text == "hello world"
        assert truncated is False

    def test_truncates_at_limit(self):
        text, truncated = read_capped_stream(iter([b"abc", b"def"]), 5)
        assert text == "abcde"
        assert truncated is True

    def test_accepts_bytes_and_none(self):
        assert read_capped_stream(b"hello", 100) == ("hello", False)
        assert read_capped_stream(None, 100) == ("", False)

    def test_closes_the_stream(self):
        class Closeable:
            def __init__(self):
                self.chunks = iter([b"hello"])
                self.closed = False

            def __iter__(self):
                return self.chunks

            def close(self):
                self.closed = True

        stream = Closeable()
        assert read_capped_stream(stream, 100) == ("hello", False)
        assert stream.closed is True


class TestOutputExtraction:
    def _output(self, tmp_path: Path) -> Path:
        return tmp_path / "request"

    def test_extracts_regular_files_atomically(self, tmp_path: Path):
        executor = DockerExecutor(client=MagicMock())
        output = self._output(tmp_path)
        payload = _tar_bytes(
            [
                ("output/a.txt", "alpha"),
                ("output/nested/b.txt", "beta"),
            ]
        )

        executor._extract_archive(iter([payload]), output)

        assert (output / "a.txt").read_text() == "alpha"
        assert (output / "nested" / "b.txt").read_text() == "beta"
        assert not (output / "output").exists()
        assert not (tmp_path / ".request.partial").exists()

    def test_extract_output_reads_the_docker_archive(self, tmp_path: Path):
        executor = DockerExecutor(client=MagicMock())
        container = MagicMock()
        container.get_archive.return_value = (
            iter([_tar_bytes([("output/result.csv", "a,b\n1,2\n")])]),
            None,
        )
        output = self._output(tmp_path)

        executor._extract_output(container, output)

        container.get_archive.assert_called_once_with("/output")
        assert (output / "result.csv").read_text() == "a,b\n1,2\n"

    def test_rejects_path_traversal(self, tmp_path: Path):
        executor = DockerExecutor(client=MagicMock())
        output = self._output(tmp_path)
        payload = _tar_bytes([("output/../evil.txt", "bad")])

        with pytest.raises(ValueError, match="Path traversal"):
            executor._extract_archive(iter([payload]), output)

        assert not (tmp_path / "evil.txt").exists()
        assert not output.exists()
        assert not (tmp_path / ".request.partial").exists()

    @pytest.mark.parametrize("entry_type", [tarfile.SYMTYPE, tarfile.LNKTYPE])
    def test_rejects_links(self, tmp_path: Path, entry_type):
        executor = DockerExecutor(client=MagicMock())
        output = self._output(tmp_path)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo(name="output/link")
            info.type = entry_type
            info.linkname = "/etc/passwd"
            tar.addfile(info)

        with pytest.raises(ValueError, match="Symlink"):
            executor._extract_archive(iter([buf.getvalue()]), output)

        assert not output.exists()
        assert not (tmp_path / ".request.partial").exists()

    def test_rejects_unsupported_entry_types(self, tmp_path: Path):
        executor = DockerExecutor(client=MagicMock())
        output = self._output(tmp_path)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo(name="output/fifo")
            info.type = tarfile.FIFOTYPE
            tar.addfile(info)

        with pytest.raises(ValueError, match="Unsupported entry type"):
            executor._extract_archive(iter([buf.getvalue()]), output)

        assert not output.exists()

    def test_rejects_oversized_archive(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(docker_module, "MAX_EXTRACT_SIZE", 3)
        executor = DockerExecutor(client=MagicMock())
        output = self._output(tmp_path)
        payload = _tar_bytes([("output/large.txt", "abcd")])

        with pytest.raises(ValueError, match="maximum size"):
            executor._extract_archive(iter([payload]), output)

        assert not output.exists()
        assert not (tmp_path / ".request.partial").exists()

    def test_rejects_excessive_member_count(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(docker_module, "MAX_OUTPUT_MEMBERS", 1)
        executor = DockerExecutor(client=MagicMock())
        output = self._output(tmp_path)
        payload = _tar_bytes(
            [
                ("output/a.txt", "a"),
                ("output/b.txt", "b"),
            ]
        )

        with pytest.raises(ValueError, match="member count"):
            executor._extract_archive(iter([payload]), output)

        assert not output.exists()
        assert not (tmp_path / ".request.partial").exists()

    def test_skips_the_archive_root_directory(self, tmp_path: Path):
        executor = DockerExecutor(client=MagicMock())
        output = self._output(tmp_path)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            root = tarfile.TarInfo(name="output")
            root.type = tarfile.DIRTYPE
            tar.addfile(root)
            data = b"result"
            info = tarfile.TarInfo(name="output/result.txt")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

        executor._extract_archive(iter([buf.getvalue()]), output)

        assert not (output / "output").exists()
        assert (output / "result.txt").read_bytes() == b"result"


class TestContainerLifecycle:
    def test_create_passes_log_rotation(self, tmp_path: Path):
        executor, client, _ = _executor()
        with (
            patch.object(executor, "_put_directory"),
            patch.object(executor, "_extract_output"),
        ):
            _run(executor, tmp_path / "out")

        log_config = client.containers.create.call_args.kwargs["log_config"]
        assert log_config.type == "json-file"
        assert log_config.config["max-size"] == "10m"
        assert log_config.config["max-file"] == "3"

    def test_container_removed_when_injection_fails(self, tmp_path: Path):
        executor, _, container = _executor()
        with patch.object(executor, "_put_directory", side_effect=RuntimeError("bad")):
            with pytest.raises(RuntimeError, match="bad"):
                _run(executor, tmp_path / "out")

        container.remove.assert_called_once_with(force=True)

    def test_container_removed_when_start_fails(self, tmp_path: Path):
        executor, _, container = _executor()
        container.start.side_effect = RuntimeError("start failed")
        with patch.object(executor, "_put_directory"):
            with pytest.raises(RuntimeError, match="start failed"):
                _run(executor, tmp_path / "out")

        container.remove.assert_called_once_with(force=True)

    def test_container_removed_when_extraction_fails(self, tmp_path: Path):
        executor, _, container = _executor()
        with (
            patch.object(executor, "_put_directory"),
            patch.object(executor, "_extract_output", side_effect=ValueError("bad")),
        ):
            with pytest.raises(ValueError, match="bad"):
                _run(executor, tmp_path / "out")

        container.remove.assert_called_once_with(force=True)

    def test_container_removed_when_log_capture_fails(self, tmp_path: Path):
        executor, _, container = _executor()
        container.logs.side_effect = RuntimeError("logs failed")
        with (
            patch.object(executor, "_put_directory"),
            patch.object(executor, "_extract_output"),
        ):
            with pytest.raises(RuntimeError, match="logs failed"):
                _run(executor, tmp_path / "out")

        container.remove.assert_called_once_with(force=True)

    def test_timeout_still_removes_container(self, tmp_path: Path):
        executor, _, container = _executor()
        container.stop.side_effect = DockerException("stop failed")
        with (
            patch.object(executor, "_put_directory"),
            patch.object(executor, "_poll_container", side_effect=TimeoutError()),
        ):
            with pytest.raises(TimeoutError):
                _run(executor, tmp_path / "out")

        container.stop.assert_called_once()
        container.remove.assert_called_once_with(force=True)

    def test_removal_failure_does_not_fail_a_successful_run(self, tmp_path: Path):
        executor, _, container = _executor()
        container.remove.side_effect = DockerException("remove failed")
        with (
            patch.object(executor, "_put_directory"),
            patch.object(executor, "_extract_output"),
        ):
            result = _run(executor, tmp_path / "out")

        assert result.exit_code == 0
        container.remove.assert_called_once_with(force=True)

    def test_logs_are_truncated(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(docker_module, "MAX_CAPTURED_LOG_BYTES", 5)
        executor, _, container = _executor()
        container.logs.side_effect = [b"abcdef", b"ghijkl"]
        with (
            patch.object(executor, "_put_directory"),
            patch.object(executor, "_extract_output"),
        ):
            result = _run(executor, tmp_path / "out")

        assert "abcde" in result.stdout
        assert "stdout truncated at 5 bytes" in result.stdout
        assert "ghijk" in result.stderr
        assert "stderr truncated at 5 bytes" in result.stderr


class TestScratchExecution:
    def test_scratch_bind_mounts_and_read_only_rootfs(self, tmp_path: Path):
        executor, client, container = _executor()
        analysis = tmp_path / "analysis"
        analysis.mkdir()
        scratch = tmp_path / "scratch"
        # The host provisioner creates these; the executor only mounts them.
        for name in ("work", "output", "docker"):
            (scratch / name).mkdir(parents=True, exist_ok=True)

        with (
            patch.object(executor, "_put_directory") as put_directory,
            patch.object(executor, "_extract_output"),
        ):
            executor.run(
                image="test:latest",
                analysis_dir=analysis,
                command=["python", "run.py"],
                mounts=[],
                output_dir=tmp_path / "out",
                timeout=60,
                env={},
                scratch_dir=scratch,
                group_id=300007,
                workflow=True,
            )

        kwargs = client.containers.create.call_args.kwargs
        volumes = kwargs["volumes"]
        # Both classes run read-only: the bundle is bind-mounted, so the
        # workflow class's inner daemon no longer needs a writable rootfs. Its
        # cgroup is writable because sysbox-mgr runs with --relaxed-read-only,
        # which does not relax the container's own filesystem.
        assert kwargs["read_only"] is True
        # The job's group is how it reaches its scratch without world access.
        assert kwargs["group_add"] == ["300007"]
        assert volumes[str(analysis.resolve())] == {
            "bind": "/analysis",
            "mode": "ro",
        }
        assert volumes[str((scratch / "work").resolve())] == {
            "bind": "/work",
            "mode": "rw",
        }
        assert volumes[str((scratch / "output").resolve())] == {
            "bind": "/output",
            "mode": "rw",
        }
        assert volumes[str((scratch / "docker").resolve())] == {
            "bind": "/var/lib/docker",
            "mode": "rw",
        }
        assert "/run" in kwargs["tmpfs"]
        put_directory.assert_not_called()
        container.remove.assert_called_once_with(force=True)
