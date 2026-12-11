from types import SimpleNamespace

import pytest

from app.services.outputs_manifest import (
    OUTPUTS_FILENAME,
    OutputsManifestError,
    apply_outputs_manifest,
    read_outputs_manifest,
)


def _write(tmp_path, content):
    (tmp_path / OUTPUTS_FILENAME).write_text(content)


def test_absent_manifest_returns_none(tmp_path):
    assert read_outputs_manifest(tmp_path) is None


def test_reads_and_deduplicates(tmp_path):
    _write(
        tmp_path,
        "outputs:\n  - summary.csv\n  - figures/plot.png\n  - summary.csv\n",
    )
    assert read_outputs_manifest(tmp_path) == ["summary.csv", "figures/plot.png"]


def test_empty_list_is_a_valid_declaration(tmp_path):
    _write(tmp_path, "outputs: []\n")
    assert read_outputs_manifest(tmp_path) == []


def test_empty_key_is_an_empty_declaration(tmp_path):
    _write(tmp_path, "outputs:\n")
    assert read_outputs_manifest(tmp_path) == []


def test_rejects_absolute_paths(tmp_path):
    _write(tmp_path, "outputs:\n  - /etc/passwd\n")
    with pytest.raises(OutputsManifestError):
        read_outputs_manifest(tmp_path)


def test_rejects_parent_traversal(tmp_path):
    _write(tmp_path, "outputs:\n  - ../secret.csv\n")
    with pytest.raises(OutputsManifestError):
        read_outputs_manifest(tmp_path)


def test_rejects_missing_outputs_key(tmp_path):
    _write(tmp_path, "something: else\n")
    with pytest.raises(OutputsManifestError):
        read_outputs_manifest(tmp_path)


def test_rejects_non_list_outputs(tmp_path):
    _write(tmp_path, "outputs: summary.csv\n")
    with pytest.raises(OutputsManifestError):
        read_outputs_manifest(tmp_path)


def test_apply_sets_declared(tmp_path):
    _write(tmp_path, "outputs:\n  - summary.csv\n")
    bundle = SimpleNamespace(outputs=[], outputs_declared=False)

    apply_outputs_manifest(bundle, tmp_path)

    assert bundle.outputs == ["summary.csv"]
    assert bundle.outputs_declared is True


def test_apply_clears_when_absent_and_requested(tmp_path):
    bundle = SimpleNamespace(outputs=["old.csv"], outputs_declared=True)

    apply_outputs_manifest(bundle, tmp_path, clear_when_absent=True)

    assert bundle.outputs == []
    assert bundle.outputs_declared is False
