from unittest.mock import patch

from app.builders import sandbox
from app.builders.sandbox import (
    BuildPolicy,
    container_run_kwargs,
    docker_client,
    dockerfile_build_kwargs,
    resolve_build_policy,
)
from app.core.config import settings


class TestResolveBuildPolicy:
    def test_defaults_come_from_settings(self):
        policy = resolve_build_policy()
        assert policy.docker_host == settings.build_docker_host
        assert policy.network_mode == settings.build_network_mode
        assert policy.mem_limit == settings.build_mem_limit
        assert policy.nano_cpus == int(settings.build_cpu_limit * 1e9)
        assert policy.pids_limit == settings.build_pids_limit
        assert policy.headroom_check is settings.build_headroom_check

    def test_describe_is_serialisable(self):
        policy = BuildPolicy(docker_host="tcp://build:2375", network_mode="none")
        described = policy.describe()
        assert described["docker_host"] == "tcp://build:2375"
        assert described["network_mode"] == "none"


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


class TestDockerClient:
    @patch("app.builders.sandbox.docker.DockerClient")
    def test_uses_dedicated_daemon_when_configured(self, mock_docker_client):
        policy = BuildPolicy(docker_host="unix:///run/ferry-build/docker.sock")
        client = docker_client(policy, timeout=60)
        mock_docker_client.assert_called_once_with(
            base_url="unix:///run/ferry-build/docker.sock", timeout=60
        )
        assert client is mock_docker_client.return_value

    @patch("app.builders.sandbox.docker.from_env")
    def test_uses_default_daemon_when_not_configured(self, mock_from_env):
        policy = BuildPolicy(docker_host="")
        client = docker_client(policy)
        mock_from_env.assert_called_once_with()
        assert client is mock_from_env.return_value

    @patch("app.builders.sandbox.docker.from_env")
    def test_passes_timeout_to_default_daemon(self, mock_from_env):
        docker_client(BuildPolicy(docker_host=""), timeout=900)
        mock_from_env.assert_called_once_with(timeout=900)


def test_sandbox_exports():
    for name in (
        "BuildPolicy",
        "container_run_kwargs",
        "docker_client",
        "dockerfile_build_kwargs",
        "resolve_build_policy",
    ):
        assert name in sandbox.__all__
