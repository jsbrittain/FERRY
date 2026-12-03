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
            "app.builders.nextflow.docker.from_env", lambda **kwargs: FakeClient()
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
            "app.builders.nextflow.docker.from_env", lambda **kwargs: FakeClient()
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

    def test_missing_manifest_raises(self, tmp_path: Path):
        from types import SimpleNamespace

        with pytest.raises(ManifestError):
            apply_manifest(SimpleNamespace(), tmp_path)
