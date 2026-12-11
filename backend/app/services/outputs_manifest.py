"""Expected-output declaration carried with an Analysis Bundle.

``outputs.yml`` at the bundle root declares the files an analysis expects to
produce. It is reviewed with the code and stored in ``AnalysisBundle.outputs``;
the release policy uses it to tell declared outputs from unexpected ones.

A missing file is not an error at upload time (the bundle may still be being
assembled) but it is visible to the release policy. A malformed file is an
error at submission.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

import yaml

OUTPUTS_FILENAME = "outputs.yml"


class OutputsManifestError(ValueError):
    """Raised when outputs.yml exists but is not a valid declaration."""


def read_outputs_manifest(bundle_path: Path) -> list[str] | None:
    """Return the declared outputs, or None when the file is absent."""
    path = bundle_path / OUTPUTS_FILENAME
    if not path.is_file():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise OutputsManifestError(f"{OUTPUTS_FILENAME}: {exc}") from exc

    if not isinstance(data, dict) or "outputs" not in data:
        raise OutputsManifestError(
            f"{OUTPUTS_FILENAME} must contain a top-level 'outputs' list"
        )
    outputs = data["outputs"]
    if outputs is None:
        # "outputs:" with no entries is an explicit empty declaration.
        return []
    if not isinstance(outputs, list):
        raise OutputsManifestError(f"'outputs' in {OUTPUTS_FILENAME} must be a list")

    cleaned: list[str] = []
    for item in outputs:
        if not isinstance(item, str) or not item.strip():
            raise OutputsManifestError("each output must be a non-empty string")
        value = item.strip().replace("\\", "/")
        parts = PurePosixPath(value).parts
        if value.startswith("/") or any(part == ".." for part in parts):
            raise OutputsManifestError(
                f"output path must be relative and must not contain '..': {item}"
            )
        if value != "." and value not in cleaned:
            cleaned.append(value)
    return cleaned


def apply_outputs_manifest(
    bundle,
    bundle_path: Path,
    *,
    clear_when_absent: bool = False,
) -> list[str] | None:
    """Store the declaration on the bundle.

    ``clear_when_absent`` is used when a bundle file changes: removing
    outputs.yml should remove the stale declaration. At submission the default
    keeps any outputs set through the API for programmatic clients.
    """
    outputs = read_outputs_manifest(bundle_path)
    if outputs is None:
        if clear_when_absent:
            bundle.outputs = []
            bundle.outputs_declared = False
        return None
    bundle.outputs = outputs
    bundle.outputs_declared = True
    return outputs
