from pathlib import Path

import pytest

from app.builders.nextflow import NextflowBuilder, _split_ref
from app.services.nextflow_bundle import (
    ManifestError,
    apply_manifest,
    declared_containers,
    parse_manifest,
    read_manifest,
)

MANIFEST = """
source:
  repo: https://github.com/artic-network/bdbv-genepi-nf
  commit: af5be65ddb10cbf58aeb9f29d39e18e9bbd31e31
images:
  - articnetworkorg/bdbv-genepi:1.0.10
"""

CONFIG = """
params {
    wf {
          container = "articnetworkorg/bdbv-genepi"
          container_version = "1.0.10"
        }
}

process {
    container = "${params.wf.container}:${params.wf.container_version}"
}
"""


class TestParseManifest:
    def test_reads_images_and_source(self):
        manifest = parse_manifest(MANIFEST)
        assert manifest.images == ["articnetworkorg/bdbv-genepi:1.0.10"]
        assert manifest.source_repo == "https://github.com/artic-network/bdbv-genepi-nf"
        assert manifest.source_commit.startswith("af5be65")

    def test_rejects_missing_images(self):
        with pytest.raises(ManifestError, match="non-empty list"):
            parse_manifest("source:\n  repo: x\n")

    def test_rejects_empty_images(self):
        with pytest.raises(ManifestError, match="non-empty list"):
            parse_manifest("images: []\n")

    @pytest.mark.parametrize(
        "ref",
        [
            "has space",
            "repo/name:",
            "-leading-dash",
            "repo/name@sha256:not-a-digest",
        ],
    )
    def test_rejects_invalid_references(self, ref):
        with pytest.raises(ManifestError, match="invalid image reference"):
            parse_manifest(f"images:\n  - '{ref}'\n")

    def test_accepts_digest_reference(self):
        digest = "a" * 64
        manifest = parse_manifest(f"images:\n  - repo/name@sha256:{digest}\n")
        assert manifest.images == [f"repo/name@sha256:{digest}"]

    def test_deduplicates_images(self):
        manifest = parse_manifest("images:\n  - a/b:1\n  - a/b:1\n")
        assert manifest.images == ["a/b:1"]

    def test_rejects_non_mapping(self):
        with pytest.raises(ManifestError, match="mapping"):
            parse_manifest("- a\n- b\n")

    def test_rejects_invalid_yaml(self):
        with pytest.raises(ManifestError, match="not valid YAML"):
            parse_manifest("images: [unclosed\n")

    def test_platform_defaults_to_auto(self):
        manifest = parse_manifest(MANIFEST)
        assert manifest.platform == "auto"

    def test_platform_is_optional_and_normalized(self):
        manifest = parse_manifest(MANIFEST + "platform: Linux/AMD64\n")
        assert manifest.platform == "linux/amd64"

    def test_rejects_invalid_platform(self):
        with pytest.raises(ManifestError, match="invalid platform"):
            parse_manifest(MANIFEST + "platform: amd64\n")

    def test_platforms_default_to_empty(self):
        manifest = parse_manifest(MANIFEST)
        assert manifest.platforms == {}

    def test_parses_per_image_platforms(self):
        manifest = parse_manifest(
            MANIFEST + "platforms:\n  articnetworkorg/bdbv-genepi:1.0.10: Linux/AMD64\n"
        )
        assert manifest.platforms == {
            "articnetworkorg/bdbv-genepi:1.0.10": "linux/amd64"
        }

    def test_platforms_ignore_auto(self):
        # 'auto' is the absence of a pin, so it is not recorded as one.
        manifest = parse_manifest(
            MANIFEST + "platforms:\n  articnetworkorg/bdbv-genepi:1.0.10: auto\n"
        )
        assert manifest.platforms == {}

    def test_rejects_platform_for_undeclared_image(self):
        # A typo would otherwise silently pin nothing.
        with pytest.raises(ManifestError, match="which 'images' does not declare"):
            parse_manifest(MANIFEST + "platforms:\n  other/tool:1.0: linux/amd64\n")

    def test_rejects_invalid_per_image_platform(self):
        with pytest.raises(ManifestError, match="invalid platforms"):
            parse_manifest(
                MANIFEST + "platforms:\n  articnetworkorg/bdbv-genepi:1.0.10: amd64\n"
            )

    def test_rejects_platforms_that_are_not_a_mapping(self):
        with pytest.raises(ManifestError, match="'platforms' must be a mapping"):
            parse_manifest(MANIFEST + "platforms:\n  - linux/amd64\n")

    def test_read_missing_manifest(self, tmp_path: Path):
        with pytest.raises(ManifestError, match="missing ferry.yml"):
            read_manifest(tmp_path)


class TestSplitRef:
    @pytest.mark.parametrize(
        "ref,expected",
        [
            ("repo/name:1.0", ("repo/name", "1.0")),
            ("repo/name", ("repo/name", "latest")),
            ("localhost:5000/name", ("localhost:5000/name", "latest")),
            ("localhost:5000/name:2", ("localhost:5000/name", "2")),
            ("name@sha256:" + "b" * 64, ("name", "sha256:" + "b" * 64)),
        ],
    )
    def test_split(self, ref, expected):
        assert _split_ref(ref) == expected


class TestDeclaredContainers:
    def test_reads_params_pattern(self, tmp_path: Path):
        (tmp_path / "nextflow.config").write_text(CONFIG)
        assert declared_containers(tmp_path) == ["articnetworkorg/bdbv-genepi:1.0.10"]

    def test_reads_literal(self, tmp_path: Path):
        (tmp_path / "nextflow.config").write_text(
            "process {\n  container = 'biocontainers/tool:1.2'\n}\n"
        )
        assert declared_containers(tmp_path) == ["biocontainers/tool:1.2"]

    def test_ignores_dynamic_reference(self, tmp_path: Path):
        (tmp_path / "nextflow.config").write_text(
            'process {\n  container = "${params.tool}"\n}\n'
        )
        assert declared_containers(tmp_path) == []

    def test_missing_config(self, tmp_path: Path):
        assert declared_containers(tmp_path) == []


class TestBuilder:
    def test_dependency_hash_is_stable_and_image_sensitive(self, tmp_path: Path):
        (tmp_path / "ferry.yml").write_text(MANIFEST)
        builder = NextflowBuilder()
        first = builder.dependency_hash(tmp_path)
        assert first == builder.dependency_hash(tmp_path)

        (tmp_path / "ferry.yml").write_text(MANIFEST.replace("1.0.10", "1.0.9"))
        assert builder.dependency_hash(tmp_path) != first

    def test_dependency_hash_ignores_comments(self, tmp_path: Path):
        (tmp_path / "ferry.yml").write_text(MANIFEST)
        builder = NextflowBuilder()
        first = builder.dependency_hash(tmp_path)
        (tmp_path / "ferry.yml").write_text("# a new comment\n" + MANIFEST)
        assert builder.dependency_hash(tmp_path) == first

    def test_dependency_hash_requires_manifest(self, tmp_path: Path):
        with pytest.raises(ManifestError):
            NextflowBuilder().dependency_hash(tmp_path)

    def test_dependency_hash_is_config_sensitive(self, tmp_path: Path):
        # nextflow.config decides which images tasks request and which platform
        # they ask for. A changed config must not reuse an image built for the
        # previous one, because the pre-build checks are skipped with the build.
        (tmp_path / "ferry.yml").write_text(MANIFEST)
        builder = NextflowBuilder()
        (tmp_path / "nextflow.config").write_text(CONFIG)
        first = builder.dependency_hash(tmp_path)
        (tmp_path / "nextflow.config").write_text(
            CONFIG + "\nprocess { containerPlatform = 'linux/amd64' }\n"
        )
        assert builder.dependency_hash(tmp_path) != first
        # Stable for identical content.
        assert builder.dependency_hash(tmp_path) == builder.dependency_hash(tmp_path)

    def test_detects_tag_drift(self, tmp_path: Path):
        builder = NextflowBuilder()
        (tmp_path / "nextflow.config").write_text(
            CONFIG.replace('"1.0.10"', '"1.0.11"')
        )
        error = builder._check_declared_against_pipeline(
            tmp_path, ["articnetworkorg/bdbv-genepi:1.0.10"]
        )
        assert error is not None
        assert "1.0.11" in error and "1.0.10" in error

    def test_accepts_matching_tag(self, tmp_path: Path):
        builder = NextflowBuilder()
        (tmp_path / "nextflow.config").write_text(CONFIG)
        assert (
            builder._check_declared_against_pipeline(
                tmp_path, ["articnetworkorg/bdbv-genepi:1.0.10"]
            )
            is None
        )

    def test_registered_for_nextflow_runtime(self):
        from app.builders.registry import registry

        builder = registry.get_for_runtime("nextflow-1.0")
        assert builder is not None
        assert builder.identifier() == "nextflow"

    def test_runtime_identity_includes_digest(self):
        from types import SimpleNamespace

        environment = SimpleNamespace(
            runtime="nextflow-25.10",
            image_reference="ferry/nextflow-25.10:latest",
            runtime_digest="sha256:" + "c" * 64,
        )
        identity = NextflowBuilder().runtime_identity(environment)
        assert "nextflow-25.10" in identity
        assert "sha256:" in identity

    def test_runtime_identity_without_environment(self):
        assert NextflowBuilder().runtime_identity(None) == ""

    def test_runtime_identity_without_digest(self):
        from types import SimpleNamespace

        environment = SimpleNamespace(
            runtime="nextflow-25.10",
            image_reference="ferry/nextflow-25.10:latest",
            runtime_digest="",
        )
        identity = NextflowBuilder().runtime_identity(environment)
        assert identity.endswith("ferry/nextflow-25.10:latest")

    def test_build_marks_missing_sysbox_runtime(self, tmp_path: Path, monkeypatch):
        class FakeClient:
            def info(self):
                return {"Runtimes": {"runc": {"path": "/usr/bin/runc"}}}

        monkeypatch.setattr(
            "app.builders.nextflow.docker_client", lambda *args, **kwargs: FakeClient()
        )
        (tmp_path / "ferry.yml").write_text(MANIFEST)
        (tmp_path / "nextflow.config").write_text(CONFIG)

        result = NextflowBuilder().build(
            bundle_path=tmp_path,
            dockerfile=None,
            base_image="ferry/nextflow-25.10:latest",
            image_tag="ferry/builds/nextflow-25.10:test",
        )

        assert result.success is False
        # The marker is what lets the acceptance test skip instead of fail.
        assert "SYSBOX_RUNTIME_UNAVAILABLE" in result.build_log

    def test_build_proceeds_when_sysbox_is_registered(
        self, tmp_path: Path, monkeypatch
    ):
        from docker.errors import ImageNotFound

        class FakeImages:
            def get(self, name):
                raise ImageNotFound(name)

        class FakeClient:
            images = FakeImages()

            def info(self):
                return {"Runtimes": {"runc": {}, "sysbox-runc": {}}}

        monkeypatch.setattr(
            "app.builders.nextflow.docker_client", lambda *args, **kwargs: FakeClient()
        )
        (tmp_path / "ferry.yml").write_text(MANIFEST)
        (tmp_path / "nextflow.config").write_text(CONFIG)

        result = NextflowBuilder().build(
            bundle_path=tmp_path,
            dockerfile=None,
            base_image="ferry/nextflow-25.10:latest",
            image_tag="ferry/builds/nextflow-25.10:test",
        )

        assert "SYSBOX_RUNTIME_UNAVAILABLE" not in result.build_log
        assert "not available locally" in result.build_log


class TestApplyManifest:
    def test_populates_declared_images_and_provenance(self, tmp_path: Path):
        from types import SimpleNamespace

        (tmp_path / "ferry.yml").write_text(MANIFEST)
        bundle = SimpleNamespace(images=[], source_repo="", source_commit="")
        apply_manifest(bundle, tmp_path)
        assert bundle.images == ["articnetworkorg/bdbv-genepi:1.0.10"]
        assert bundle.source_repo == "https://github.com/artic-network/bdbv-genepi-nf"
        assert bundle.source_commit.startswith("af5be65")

    def test_copies_per_image_platforms(self, tmp_path: Path):
        from types import SimpleNamespace

        (tmp_path / "ferry.yml").write_text(
            MANIFEST + "platforms:\n  articnetworkorg/bdbv-genepi:1.0.10: linux/amd64\n"
        )
        bundle = SimpleNamespace(
            images=[], source_repo="", source_commit="", image_platforms={"stale": "x"}
        )
        apply_manifest(bundle, tmp_path)
        # Replacement, not merge: the manifest is the authority.
        assert bundle.image_platforms == {
            "articnetworkorg/bdbv-genepi:1.0.10": "linux/amd64"
        }

    def test_missing_manifest_raises(self, tmp_path: Path):
        from types import SimpleNamespace

        with pytest.raises(ManifestError):
            apply_manifest(SimpleNamespace(), tmp_path)


class TestBuildLogCapture:
    def test_caps_captured_build_logs(self, monkeypatch):
        from app.builders import nextflow as nextflow_module

        monkeypatch.setattr(nextflow_module, "MAX_BUILD_LOG_BYTES", 5)

        class FakeContainer:
            def __init__(self):
                self.stream = None

            def logs(self, stream=False):
                self.stream = stream
                return b"abcdefghijkl"

        container = FakeContainer()
        text = NextflowBuilder._container_logs(container)
        assert "abcde" in text
        assert "build log truncated at 5 bytes" in text
        # A streaming read would follow a live build container until it exits.
        assert container.stream is False

    def test_returns_full_build_log_under_limit(self):
        class FakeContainer:
            def logs(self, stream=False):
                return b"complete"

        assert NextflowBuilder._container_logs(FakeContainer()) == "complete"


class TestBuildContainerConfiguration:
    def test_build_container_has_log_rotation(self, tmp_path: Path, monkeypatch):
        from app.execution.platform_policy import native_platform

        native = native_platform()

        class FakeRegistryData:
            attrs = {
                "Platforms": [
                    {"os": "linux", "architecture": "amd64"},
                    {"os": "linux", "architecture": "arm64"},
                ]
            }

        class FakeImages:
            def get(self, name):
                return object()

            def get_registry_data(self, name):
                return FakeRegistryData()

        class FakeApi:
            def __init__(self):
                self.commits = []

            def commit(self, **kwargs):
                self.commits.append(kwargs)

        class FakeContainer:
            id = "build-container"
            status = "running"

            def __init__(self):
                self.removed = False

            def reload(self):
                pass

            def logs(self, stream=False):
                payload = (
                    "== pull image\n"
                    f"FERRY_IMAGE_PLATFORM|articnetworkorg/bdbv-genepi:1.0.10|{native}\n"
                    "FERRY_IMAGE_DIGEST|articnetworkorg/bdbv-genepi:1.0.10|"
                    "sha256:" + "d" * 64 + "\n"
                    "FERRY_COMMIT_READY\n"
                ).encode()
                return iter([payload]) if stream else payload

            def remove(self, force=False):
                self.removed = True

        class FakeContainers:
            def __init__(self):
                self.kwargs = None
                self.container = FakeContainer()

            def run(self, image, **kwargs):
                self.kwargs = kwargs
                return self.container

        class FakeClient:
            def __init__(self):
                self.images = FakeImages()
                self.api = FakeApi()
                self.containers = FakeContainers()

            def info(self):
                return {
                    "Architecture": native.split("/")[1],
                    "OSType": "linux",
                    "Runtimes": {"runc": {}, "sysbox-runc": {}},
                }

        client = FakeClient()
        monkeypatch.setattr(
            "app.builders.nextflow.docker_client", lambda *args, **kwargs: client
        )
        (tmp_path / "ferry.yml").write_text(MANIFEST)
        (tmp_path / "nextflow.config").write_text(CONFIG)

        result = NextflowBuilder().build(
            bundle_path=tmp_path,
            dockerfile=None,
            base_image="ferry/nextflow-25.10:latest",
            image_tag="ferry/builds/nextflow-25.10:test",
        )

        assert result.success is True
        assert result.platforms["articnetworkorg/bdbv-genepi:1.0.10"] == native
        assert result.emulated_platforms == []
        log_config = client.containers.kwargs["log_config"]
        assert log_config.type == "json-file"
        assert log_config.config["max-size"] == "10m"
        assert log_config.config["max-file"] == "3"
        assert client.containers.container.removed is True


class TestPlatformResolution:
    @staticmethod
    def _client(platforms):
        class Data:
            attrs = {
                "Platforms": [
                    {"os": "linux", "architecture": architecture}
                    for architecture in platforms
                ]
            }

        class Images:
            def get_registry_data(self, ref):
                return Data()

        class Client:
            images = Images()

            def info(self):
                return {"Architecture": "arm64", "OSType": "linux"}

        return Client()

    def test_auto_chooses_native_when_available(self):
        builder = NextflowBuilder()
        specs, error = builder._resolve_image_platforms(
            self._client(["amd64", "arm64"]),
            ["repo/tool:1"],
            "auto",
            "linux/arm64",
        )
        assert error is None
        assert specs[0][1] == "linux/arm64"

    def test_auto_falls_back_to_emulated_image(self, monkeypatch):
        from app.core.config import settings

        monkeypatch.setattr(settings, "execution_emulation_enabled", True)
        monkeypatch.setattr(settings, "execution_emulation_platform", "linux/amd64")
        builder = NextflowBuilder()
        specs, error = builder._resolve_image_platforms(
            self._client(["amd64"]),
            ["repo/tool:1"],
            "auto",
            "linux/arm64",
        )
        assert error is None
        assert specs[0][1] == "linux/amd64"

    def test_auto_fails_when_emulation_is_disabled(self, monkeypatch):
        from app.core.config import settings

        monkeypatch.setattr(settings, "execution_emulation_enabled", False)
        builder = NextflowBuilder()
        specs, error = builder._resolve_image_platforms(
            self._client(["amd64"]),
            ["repo/tool:1"],
            "auto",
            "linux/arm64",
        )
        assert specs == []
        assert "no platform in the allowed set" in error
        assert "repo/tool:1" in error

    def test_native_request_fails_for_foreign_only_image(self):
        builder = NextflowBuilder()
        specs, error = builder._resolve_image_platforms(
            self._client(["amd64"]),
            ["repo/tool:1"],
            "native",
            "linux/arm64",
        )
        assert specs == []
        assert "no platform in the allowed set" in error

    def test_explicit_emulated_platform_requires_host_permission(self, monkeypatch):
        from app.core.config import settings

        monkeypatch.setattr(settings, "execution_emulation_enabled", False)
        builder = NextflowBuilder()
        specs, error = builder._resolve_image_platforms(
            self._client(["amd64"]),
            ["repo/tool:1"],
            "linux/amd64",
            "linux/arm64",
        )
        assert specs == []
        assert "not available under this host's platform policy" in error

    def test_pin_overrides_auto_for_that_image_only(self):
        builder = NextflowBuilder()
        specs, error = builder._resolve_image_platforms(
            self._client(["amd64", "arm64"]),
            ["repo/native:1", "repo/amd64:1"],
            "auto",
            "linux/arm64",
            {"repo/amd64:1": "linux/amd64"},
        )
        assert error is None
        assert [(ref, selected) for ref, selected, _, _ in specs] == [
            ("repo/native:1", "linux/arm64"),
            ("repo/amd64:1", "linux/amd64"),
        ]

    def test_pin_overrides_the_manifest_wide_platform(self):
        builder = NextflowBuilder()
        specs, error = builder._resolve_image_platforms(
            self._client(["amd64", "arm64"]),
            ["repo/tool:1"],
            "linux/amd64",
            "linux/arm64",
            {"repo/tool:1": "linux/arm64"},
        )
        assert error is None
        assert specs[0][1] == "linux/arm64"
        # An explicit pin is the only allowed platform for that image.
        assert specs[0][2] == ["linux/arm64"]

    def test_pin_outside_host_policy_is_rejected_with_context(self, monkeypatch):
        from app.core.config import settings

        monkeypatch.setattr(settings, "execution_emulation_enabled", False)
        builder = NextflowBuilder()
        specs, error = builder._resolve_image_platforms(
            self._client(["amd64", "arm64"]),
            ["repo/tool:1"],
            "auto",
            "linux/arm64",
            {"repo/tool:1": "linux/amd64"},
        )
        assert specs == []
        assert "pinned to linux/amd64" in error
        assert "EXECUTION_EMULATION_ENABLED" in error

    def test_pin_to_a_platform_the_registry_lacks_is_rejected(self):
        builder = NextflowBuilder()
        specs, error = builder._resolve_image_platforms(
            self._client(["arm64"]),
            ["repo/tool:1"],
            "auto",
            "linux/arm64",
            {"repo/tool:1": "linux/amd64"},
        )
        assert specs == []
        assert "pinned to linux/amd64" in error
        assert "the registry publishes" in error

    def test_single_manifest_is_resolved_after_pull(self):
        class Data:
            attrs = {"Platforms": None}

        class Images:
            def get_registry_data(self, ref):
                return Data()

        class Client:
            images = Images()

            def info(self):
                return {"Architecture": "arm64", "OSType": "linux"}

        builder = NextflowBuilder()
        specs, error = builder._resolve_image_platforms(
            Client(), ["repo/single:1"], "auto", "linux/arm64"
        )
        assert error is None
        assert specs[0][1] == "linux/arm64"
        assert specs[0][3] is None

    def test_parse_metadata_records_emulation(self, monkeypatch):
        from app.core.config import settings

        monkeypatch.setattr(settings, "execution_emulation_enabled", True)
        monkeypatch.setattr(settings, "execution_emulation_platform", "linux/amd64")
        log = (
            "FERRY_IMAGE_PLATFORM|repo/tool:1|linux/amd64\n"
            "FERRY_IMAGE_DIGEST|repo/tool:1|sha256:" + "e" * 64 + "\n"
        )
        platforms, digests, error = NextflowBuilder._parse_build_metadata(
            log, ["repo/tool:1"], "linux/arm64"
        )
        assert error is None
        assert platforms == {"repo/tool:1": "linux/amd64"}
        assert digests["repo/tool:1"].startswith("sha256:")
        assert platforms["repo/tool:1"] != "linux/arm64"

    def test_parse_metadata_requires_every_image(self):
        platforms, _, error = NextflowBuilder._parse_build_metadata(
            "FERRY_IMAGE_PLATFORM|repo/a:1|linux/arm64\n",
            ["repo/a:1", "repo/b:1"],
            "linux/arm64",
        )
        assert "repo/b:1" in error
        assert "repo/a:1" in platforms


class TestDeclaredPlatforms:
    def _config(self, tmp_path: Path, text: str) -> Path:
        (tmp_path / "nextflow.config").write_text(text)
        return tmp_path

    def test_reads_camel_case_directive(self, tmp_path: Path):
        from app.services.nextflow_bundle import declared_platforms

        self._config(tmp_path, "process {\n  containerPlatform = 'linux/amd64'\n}\n")
        platforms, dynamic = declared_platforms(tmp_path)
        assert platforms == ["linux/amd64"]
        assert dynamic is False

    def test_reads_snake_case_directive(self, tmp_path: Path):
        from app.services.nextflow_bundle import declared_platforms

        self._config(tmp_path, "process { container_platform = 'linux/amd64' }\n")
        platforms, _ = declared_platforms(tmp_path)
        assert platforms == ["linux/amd64"]

    def test_ignores_commented_directives(self, tmp_path: Path):
        from app.services.nextflow_bundle import declared_platforms

        self._config(
            tmp_path,
            "// containerPlatform = 'linux/amd64'\n"
            "# containerPlatform = 'linux/arm64'\n",
        )
        platforms, dynamic = declared_platforms(tmp_path)
        assert platforms == []
        assert dynamic is False

    def test_flags_dynamic_directive(self, tmp_path: Path):
        from app.services.nextflow_bundle import declared_platforms

        self._config(tmp_path, 'process { containerPlatform = "${params.plat}" }\n')
        platforms, dynamic = declared_platforms(tmp_path)
        assert platforms == []
        assert dynamic is True

    def test_missing_config(self, tmp_path: Path):
        from app.services.nextflow_bundle import declared_platforms

        platforms, dynamic = declared_platforms(tmp_path)
        assert platforms == []
        assert dynamic is False


class TestPipelinePlatformConflict:
    @staticmethod
    def _specs(*pairs):
        return [(ref, platform, [platform], [platform]) for ref, platform in pairs]

    def _manifest(self, platforms=None):
        from types import SimpleNamespace

        return SimpleNamespace(platforms=platforms or {})

    def test_conflict_is_rejected_with_both_platforms(self, tmp_path: Path):
        (tmp_path / "nextflow.config").write_text(
            "process { containerPlatform = 'linux/amd64' }\n"
        )
        builder = NextflowBuilder()
        error, warning = builder._check_platform_conflicts(
            tmp_path,
            self._manifest(),
            self._specs(("repo/tool:1", "linux/arm64")),
        )
        assert warning is None
        assert "linux/amd64" in error
        assert "linux/arm64" in error
        assert "repo/tool:1" in error
        assert "platforms:" in error

    def test_consistent_pipeline_is_accepted(self, tmp_path: Path):
        (tmp_path / "nextflow.config").write_text(
            "process { containerPlatform = 'linux/amd64' }\n"
        )
        builder = NextflowBuilder()
        error, _ = builder._check_platform_conflicts(
            tmp_path,
            self._manifest(),
            self._specs(("repo/tool:1", "linux/amd64")),
        )
        assert error is None

    def test_pin_to_the_pipeline_platform_is_accepted(self, tmp_path: Path):
        (tmp_path / "nextflow.config").write_text(
            "process { containerPlatform = 'linux/amd64' }\n"
        )
        builder = NextflowBuilder()
        error, _ = builder._check_platform_conflicts(
            tmp_path,
            self._manifest({"repo/tool:1": "linux/amd64"}),
            self._specs(("repo/tool:1", "linux/amd64")),
        )
        assert error is None

    def test_pin_to_a_different_platform_is_rejected_as_a_pin(self, tmp_path: Path):
        (tmp_path / "nextflow.config").write_text(
            "process { containerPlatform = 'linux/amd64' }\n"
        )
        builder = NextflowBuilder()
        error, _ = builder._check_platform_conflicts(
            tmp_path,
            self._manifest({"repo/tool:1": "linux/arm64"}),
            self._specs(("repo/tool:1", "linux/arm64")),
        )
        assert "pinned to linux/arm64" in error
        assert "linux/amd64" in error

    def test_dynamic_directive_warns_instead_of_rejecting(self, tmp_path: Path):
        (tmp_path / "nextflow.config").write_text(
            'process { containerPlatform = "${params.plat}" }\n'
        )
        builder = NextflowBuilder()
        error, warning = builder._check_platform_conflicts(
            tmp_path, self._manifest(), self._specs(("repo/tool:1", "linux/arm64"))
        )
        assert error is None
        assert "could not be evaluated" in warning

    def test_no_directive_is_accepted(self, tmp_path: Path):
        (tmp_path / "nextflow.config").write_text("process { container = 'x' }\n")
        builder = NextflowBuilder()
        error, warning = builder._check_platform_conflicts(
            tmp_path, self._manifest(), self._specs(("repo/tool:1", "linux/arm64"))
        )
        assert error is None
        assert warning is None


class TestEmulationNote:
    @staticmethod
    def _specs(*pairs):
        return [(ref, platform, [platform], [platform]) for ref, platform in pairs]

    def test_silent_when_everything_is_native(self):
        from app.builders.nextflow import emulation_note

        assert (
            emulation_note(self._specs(("repo/a:1", "linux/arm64")), "linux/arm64")
            is None
        )

    def test_names_the_emulated_platforms(self):
        from app.builders.nextflow import emulation_note

        note = emulation_note(
            self._specs(("repo/a:1", "linux/arm64"), ("repo/b:1", "linux/amd64")),
            "linux/arm64",
        )
        assert "linux/amd64" in note
        assert "linux/arm64" not in note
        assert "slower than native" in note

    def test_deduplicates_the_platform_list(self):
        from app.builders.nextflow import emulation_note

        note = emulation_note(
            self._specs(("repo/a:1", "linux/amd64"), ("repo/b:1", "linux/amd64")),
            "linux/arm64",
        )
        assert note.count("linux/amd64") == 1
