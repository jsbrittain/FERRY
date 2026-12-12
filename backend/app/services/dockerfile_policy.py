"""Validation for trusted-user Custom Build Dockerfiles.

Custom builds are disabled by default and grant-only. When an administrator
enables them, the Dockerfile may extend the selected execution environment but
must not introduce an arbitrary base image or fetch content from a URL. Those
operations happen in the Docker daemon rather than inside the build container,
so they would bypass the build network policy.
"""

from __future__ import annotations

import shlex
from pathlib import Path

ALLOWED_BASE_IMAGES = {"${BASE_IMAGE}", "$BASE_IMAGE"}


def _instructions(text: str):
    """Yield (line number, instruction) with continuations joined."""
    start_line = 0
    current = ""
    for index, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if not current and (not stripped or stripped.startswith("#")):
            continue
        if not current:
            start_line = index
        if stripped.endswith("\\"):
            current += stripped[:-1] + " "
            continue
        current += stripped
        yield start_line, current
        current = ""
    if current:
        yield start_line, current


def _mount_source(token: str) -> str | None:
    """Return the ``from=`` value in a RUN --mount option, if any."""
    if not token.startswith("--mount="):
        return None
    for option in token[len("--mount=") :].split(","):
        if option.startswith("from="):
            return option[len("from=") :]
    return None


def _is_allowed_stage(value: str, stages: list[str]) -> bool:
    if value in stages:
        return True
    # Docker also permits numeric stage indices.
    return value.isdigit() and int(value) < len(stages)


def validate_custom_dockerfile(path: Path) -> str | None:
    """Return an error message, or None when the Dockerfile is acceptable."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return f"Could not read Dockerfile: {exc}"
    if not text.strip():
        return "Custom Build Dockerfile is empty"

    stages: list[str] = []
    for line_number, instruction in _instructions(text):
        try:
            parts = shlex.split(instruction, comments=False, posix=True)
        except ValueError:
            return f"Dockerfile line {line_number}: could not parse instruction"
        if not parts:
            continue
        keyword = parts[0].upper()

        if keyword == "FROM":
            args = parts[1:]
            while args and args[0].startswith("--"):
                args = args[1:]
            if not args:
                return f"Dockerfile line {line_number}: FROM requires an image"
            image = args[0]
            if image not in ALLOWED_BASE_IMAGES and not _is_allowed_stage(
                image, stages
            ):
                return (
                    f"Dockerfile line {line_number}: custom builds may only start "
                    "FROM ${BASE_IMAGE} or a stage built from it"
                )
            rest = args[1:]
            if rest:
                if len(rest) != 2 or rest[0].upper() != "AS" or not rest[1].strip():
                    return (
                        f"Dockerfile line {line_number}: only "
                        "'FROM ... AS <stage>' is allowed"
                    )
                stages.append(rest[1])

        elif keyword == "ADD":
            lowered = instruction.lower()
            if "://" in lowered or "git@" in lowered:
                return (
                    f"Dockerfile line {line_number}: ADD from a URL is not "
                    "allowed in a custom build"
                )

        elif keyword in {"COPY", "RUN"}:
            for token in parts[1:]:
                source = None
                if token.startswith("--from="):
                    source = token[len("--from=") :]
                elif token.startswith("from="):
                    source = token[len("from=") :]
                else:
                    source = _mount_source(token)
                if source is not None and not _is_allowed_stage(source, stages):
                    return (
                        f"Dockerfile line {line_number}: --from={source} is not "
                        "a stage built from ${BASE_IMAGE}"
                    )

    return None
