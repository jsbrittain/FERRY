"""Parsing and validation of ``ferry.yml``, the Nextflow bundle manifest.

The manifest is authored by the submitting researcher and is part of the
approved artefact, so it is validated strictly: everything it declares is
either resolved to a digest at build time or rejected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

MANIFEST_FILENAME = "ferry.yml"

# Repository names, tags and digests. Deliberately conservative: this string is
# passed to `docker pull` inside the build container.
_IMAGE_REF = re.compile(
    r"^[a-zA-Z0-9][a-zA-Z0-9._/-]*"  # repository
    r"(:[A-Za-z0-9_][A-Za-z0-9._-]{0,127})?"  # optional tag
    r"(@sha256:[a-f0-9]{64})?$"  # optional digest
)

# Platform names are pass-through values for Docker (linux/amd64,
# linux/arm64, ...). They are validated here rather than in the builder so a
# malformed manifest is rejected at upload time.
_PLATFORM = re.compile(r"^[a-z0-9]+/[a-z0-9_]+(?:/[a-z0-9_]+)?$")

# Nextflow's process directive is camelCase; some pipelines spell it snake_case.
_PLATFORM_DIRECTIVE = re.compile(r"container_?[Pp]latform\s*=\s*[\"']([^\"']+)[\"']")


class ManifestError(ValueError):
    """Raised when ferry.yml is missing, malformed, or declares something unsafe."""


@dataclass
class NextflowManifest:
    images: list[str] = field(default_factory=list)
    source_repo: str | None = None
    source_commit: str | None = None
    # "auto" resolves each image independently: native when available,
    # otherwise the host's configured emulated platform. "native" and explicit
    # platform values are advanced overrides. Normal bundles omit this.
    platform: str = "auto"
    # Per-image platform pins: image reference -> platform token. They take
    # precedence over `platform` for the image they name, which is what makes a
    # pipeline mixing native and emulated images expressible without a
    # pipeline-wide setting.
    platforms: dict[str, str] = field(default_factory=dict)

    @property
    def image_tags(self) -> list[str]:
        """The tags the pipeline will ask its inner daemon for."""
        return [ref.split("@")[0].rsplit(":", 1)[-1] for ref in self.images]


def _parse_platform(value: object, *, origin: str, field: str) -> str:
    """Validate a platform token: 'auto', 'native', or os/arch[/variant]."""
    if not isinstance(value, str):
        raise ManifestError(f"{origin}: {field} must be a string")
    platform = value.strip().lower()
    if platform not in {"auto", "native"} and not _PLATFORM.match(platform):
        raise ManifestError(
            f"{origin}: invalid {field} {value!r}; use 'auto', 'native', or an "
            "OS/architecture such as 'linux/amd64'"
        )
    return platform


def parse_manifest(text: str, *, origin: str = MANIFEST_FILENAME) -> NextflowManifest:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ManifestError(f"{origin}: not valid YAML: {e}") from e

    if not isinstance(data, dict):
        raise ManifestError(f"{origin}: expected a mapping at the top level")

    raw_images = data.get("images")
    if not isinstance(raw_images, list) or not raw_images:
        raise ManifestError(f"{origin}: 'images' must be a non-empty list")

    images: list[str] = []
    for raw in raw_images:
        if not isinstance(raw, str):
            raise ManifestError(f"{origin}: image entries must be strings")
        ref = raw.strip()
        if not _IMAGE_REF.match(ref):
            raise ManifestError(f"{origin}: invalid image reference {ref!r}")
        if ref not in images:
            images.append(ref)

    source = data.get("source") or {}
    if not isinstance(source, dict):
        raise ManifestError(f"{origin}: 'source' must be a mapping")

    repo = source.get("repo")
    commit = source.get("commit")
    if repo is not None and not isinstance(repo, str):
        raise ManifestError(f"{origin}: 'source.repo' must be a string")
    if commit is not None and not isinstance(commit, str):
        raise ManifestError(f"{origin}: 'source.commit' must be a string")

    raw_platform = data.get("platform", "auto")
    if raw_platform is None:
        raw_platform = "auto"
    platform = _parse_platform(raw_platform, origin=origin, field="platform")

    platforms: dict[str, str] = {}
    raw_platforms = data.get("platforms")
    if raw_platforms is not None:
        if not isinstance(raw_platforms, dict):
            raise ManifestError(
                f"{origin}: 'platforms' must be a mapping of image reference to "
                "platform"
            )
        for raw_ref, raw_value in raw_platforms.items():
            ref = str(raw_ref).strip()
            if ref not in images:
                raise ManifestError(
                    f"{origin}: 'platforms' names {ref!r}, which 'images' does not "
                    f"declare. Declared images: {', '.join(images)}."
                )
            value = _parse_platform(
                raw_value, origin=origin, field=f"platforms[{ref!r}]"
            )
            # 'auto' is the absence of a pin, not a pin to nothing.
            if value != "auto":
                platforms[ref] = value

    return NextflowManifest(
        images=images,
        source_repo=repo,
        source_commit=commit,
        platform=platform,
        platforms=platforms,
    )


def read_manifest(bundle_path: Path) -> NextflowManifest:
    path = bundle_path / MANIFEST_FILENAME
    if not path.is_file():
        raise ManifestError(
            f"bundle is missing {MANIFEST_FILENAME}; a Nextflow bundle must declare "
            f"its container images"
        )
    return parse_manifest(path.read_text(), origin=str(path))


def apply_manifest(bundle, bundle_path: Path) -> None:
    """Copy the declared images and provenance onto an AnalysisBundle.

    Raises ManifestError if the bundle has no usable manifest; callers decide
    whether that is an upload error or a build failure.
    """
    manifest = read_manifest(bundle_path)
    bundle.images = list(manifest.images)
    bundle.image_platforms = dict(manifest.platforms)
    bundle.source_repo = manifest.source_repo or ""
    bundle.source_commit = manifest.source_commit or ""


def declared_platforms(bundle_path: Path) -> tuple[list[str], bool]:
    """Container platforms the pipeline asks for, best-effort.

    Nextflow exposes this as the ``containerPlatform`` process directive (some
    pipelines spell it ``container_platform``). Like ``declared_containers``,
    this is a text scan: it exists to catch a pipeline that pins itself to a
    platform the build did not preload, not to evaluate dynamic references.
    Returns the literal platforms found and whether a dynamic one was seen.
    """
    config = bundle_path / "nextflow.config"
    if not config.is_file():
        return [], False

    platforms: list[str] = []
    dynamic = False
    for line in config.read_text().splitlines():
        stripped = line.strip()
        if stripped.startswith("//") or stripped.startswith("#"):
            continue
        for match in _PLATFORM_DIRECTIVE.finditer(line):
            value = match.group(1).strip()
            if "$" in value:
                dynamic = True
                continue
            if value and value not in platforms:
                platforms.append(value)
    return platforms, dynamic


def declared_containers(bundle_path: Path) -> list[str]:
    """Container references the pipeline itself asks for, best-effort.

    Used to cross-check the declaration against ``nextflow.config``. This is a
    text scan, not an evaluation: it exists to catch a stale pin (a declared
    image the pipeline will never request, or a requested image nobody
    declared), not to resolve dynamic references.
    """
    config = bundle_path / "nextflow.config"
    if not config.is_file():
        return []

    refs: list[str] = []
    text = config.read_text()

    # container = "${params.wf.container}:${params.wf.container_version}"
    # Resolved first, so the base name inside the params block is not also
    # reported as if it were a container a task uses.
    params_base: str | None = None
    name = re.search(
        r"container\s*=\s*[\"']\$\{params\.(\w+)\.container\}:"
        r"\$\{params\.\1\.container_version\}[\"']",
        text,
    )
    if name:
        param = name.group(1)
        base = re.search(
            rf"{param}\s*\{{[^}}]*?container\s*=\s*[\"']([^\"'$]+)[\"']",
            text,
            re.DOTALL,
        )
        version = re.search(
            rf"{param}\s*\{{[^}}]*?container_version\s*=\s*[\"']([^\"']+)[\"']",
            text,
            re.DOTALL,
        )
        if base and version:
            params_base = base.group(1).strip()
            refs.append(f"{params_base}:{version.group(1).strip()}")

    # container = "repo/name:tag"
    for match in re.finditer(r"container\s*=\s*[\"']([^\"'$]+)[\"']", text):
        value = match.group(1).strip()
        if value and value != params_base and value not in refs:
            refs.append(value)

    return refs
