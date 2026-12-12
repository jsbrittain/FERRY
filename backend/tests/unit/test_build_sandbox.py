from unittest.mock import patch

from app.builders import sandbox
from app.builders.sandbox import (
    BuildPolicy,
    capture_resolved_dependencies,
    container_run_kwargs,
    docker_client,
    dockerfile_build_kwargs,
    resolve_build_policy,
)
from app.core.config import settings


class TestResolveBuildPolicy:
    def test_defaults_come_from_settings(self):
        policy = resolve_build_policy()
        assert policy.sandbox == "host-daemon"
        assert policy.network_mode == settings.build_network_mode
        assert policy.egress == "unrestricted"
        assert policy.mem_limit == settings.build_mem_limit
        assert policy.nano_cpus == int(settings.build_cpu_limit * 1e9)
        assert policy.pids_limit == settings.build_pids_limit
        assert policy.headroom_check is settings.build_headroom_check
        assert policy.limits_applied is False

    def test_describe_is_serialisable(self):
        policy = BuildPolicy(network_mode="none")
        described = policy.describe()
        assert described["sandbox"] == "host-daemon"
        assert described["network_mode"] == "none"
        assert described["egress"] == "unrestricted"

    def test_fingerprint_is_stable_and_policy_sensitive(self):
        first = BuildPolicy(network_mode="bridge")
        same = BuildPolicy(network_mode="bridge")
        stricter = BuildPolicy(network_mode="none")

        assert first.fingerprint() == same.fingerprint()
        assert first.fingerprint() != stricter.fingerprint()

    def test_sysbox_policy_records_applied_limits(self):
        policy = resolve_build_policy(sandbox="sysbox-runc")
        assert policy.sandbox == "sysbox-runc"
        assert policy.limits_applied is True
        assert policy.fingerprint() != resolve_build_policy().fingerprint()


class TestDockerfileBuildKwargs:
    def test_includes_network_mode(self):
        kwargs = dockerfile_build_kwargs(BuildPolicy(network_mode="ferry-build"))
        assert kwargs == {"network_mode": "ferry-build"}

    def test_omits_empty_network_mode(self):
        kwargs = dockerfile_build_kwargs(BuildPolicy(network_mode=""))
        assert kwargs == {}


class TestContainerRunKwargs:
    def test_includes_all_limits(self):
        policy = BuildPolicy(
            network_mode="none",
            mem_limit="2g",
            nano_cpus=2_000_000_000,
            pids_limit=128,
        )
        kwargs = container_run_kwargs(policy)
        assert kwargs == {
            "network_mode": "none",
            "mem_limit": "2g",
            "nano_cpus": 2_000_000_000,
            "pids_limit": 128,
        }

    def test_omits_unset_limits(self):
        policy = BuildPolicy(
            network_mode="bridge", mem_limit=None, nano_cpus=None, pids_limit=None
        )
        assert container_run_kwargs(policy) == {"network_mode": "bridge"}

    def test_caps_cpu_limit_to_the_daemon(self):
        from unittest.mock import MagicMock

        client = MagicMock()
        client.info.return_value = {"NCPU": 2}
        policy = BuildPolicy(network_mode="bridge", nano_cpus=4_000_000_000)

        kwargs = container_run_kwargs(policy, client=client)

        assert kwargs["nano_cpus"] == 2_000_000_000


class TestDockerClient:
    @patch("app.builders.sandbox.docker.from_env")
    def test_uses_local_daemon_regardless_of_policy(self, mock_from_env):
        client = docker_client(BuildPolicy(network_mode="none"))
        mock_from_env.assert_called_once_with()
        assert client is mock_from_env.return_value

    @patch("app.builders.sandbox.docker.from_env")
    def test_passes_timeout_to_local_daemon(self, mock_from_env):
        docker_client(BuildPolicy(), timeout=900)
        mock_from_env.assert_called_once_with(timeout=900)


def test_sandbox_exports():
    for name in (
        "BuildPolicy",
        "capture_resolved_dependencies",
        "container_run_kwargs",
        "docker_client",
        "dockerfile_build_kwargs",
        "resolve_build_policy",
    ):
        assert name in sandbox.__all__


class _FakeContainer:
    def __init__(self, *, status=0, stdout=b"", stderr=b""):
        self.status = status
        self.stdout = stdout
        self.stderr = stderr
        self.removed = False

    def start(self):
        pass

    def wait(self, timeout=None):
        return {"StatusCode": self.status}

    def logs(self, stdout=True, stderr=False):
        return self.stdout if stdout else self.stderr

    def remove(self, force=False):
        self.removed = True


class _FakeContainers:
    def __init__(self, container):
        self.container = container
        self.kwargs = None

    def create(self, image, **kwargs):
        self.kwargs = kwargs
        return self.container


class _FakeClient:
    def __init__(self, container):
        self.containers = _FakeContainers(container)


class TestCaptureResolvedDependencies:
    def test_captures_python_package_set(self):
        container = _FakeContainer(stdout=b"numpy==2.1.0\npandas==2.2.0\n")
        client = _FakeClient(container)

        result = capture_resolved_dependencies(
            client, "sha256:abc", builder_type="python"
        )

        assert result["format"] == "pip-freeze"
        assert result["entries"] == ["numpy==2.1.0", "pandas==2.2.0"]
        assert "error" not in result
        assert container.removed is True
        assert client.containers.kwargs["network_mode"] == "none"
        assert client.containers.kwargs["cap_drop"] == ["ALL"]

    def test_records_a_failed_probe(self):
        container = _FakeContainer(status=1, stderr=b"pip is not installed")
        client = _FakeClient(container)

        result = capture_resolved_dependencies(
            client, "sha256:abc", builder_type="conda"
        )

        assert result["format"] == "conda-explicit"
        assert result["entries"] == []
        assert "pip is not installed" in result["error"]

    def test_unknown_builder_is_recorded_not_raised(self):
        result = capture_resolved_dependencies(
            _FakeClient(_FakeContainer()), "sha256:abc", builder_type="r"
        )
        assert result["entries"] == []
        assert "no resolver" in result["error"]
