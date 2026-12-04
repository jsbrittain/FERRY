"""Image platform resolution and emulation policy.

FERRY's execution backends are Linux. The applications that consume this
module run inside the execution guest/host, so the platform decisions are made
from the Docker daemon's architecture rather than from the host OS.

The normal policy is deliberately simple:

* prefer the native image variant;
* when the image has no native variant, use the configured emulated platform
  if emulation is enabled;
* otherwise fail at build time, before a job is accepted.

The optional ``ferry.yml`` platform value is only an advanced override. It is
not required for mixed image sets because resolution is per image.
"""

from __future__ import annotations

import platform as host_platform
from dataclasses import dataclass

from app.core.config import settings

_ARCH_ALIASES = {
    "aarch64": "arm64",
    "arm64": "arm64",
    "amd64": "amd64",
    "x86_64": "amd64",
    "x86-64": "amd64",
    "i386": "386",
    "i686": "386",
}


def normalize_arch(architecture: str | None) -> str:
    if not architecture:
        return normalize_arch(host_platform.machine())
    return _ARCH_ALIASES.get(architecture.strip().lower(), architecture.lower())


def normalize_platform(platform: str) -> str:
    """Normalize an OS/architecture[/variant] value for comparison.

    Variants are discarded. FERRY's policy is architecture-level (for example,
    linux/arm64 covers arm64/v8), which is also how Docker's own platform
    matching treats the common images used here.
    """
    parts = platform.strip().lower().split("/")
    if len(parts) < 2:
        return platform.strip().lower()
    return f"{parts[0]}/{normalize_arch(parts[1])}"


def native_platform(
    *,
    architecture: str | None = None,
    os_type: str | None = None,
) -> str:
    return normalize_platform(
        f"{(os_type or 'linux').strip().lower()}/{normalize_arch(architecture)}"
    )


def emulated_platform() -> str:
    return normalize_platform(settings.execution_emulation_platform)


def allowed_platforms(native: str) -> list[str]:
    """Platforms a build may contain under the current host policy."""
    allowed = [normalize_platform(native)]
    if settings.execution_emulation_enabled:
        emulated = emulated_platform()
        if emulated not in allowed:
            allowed.append(emulated)
    return allowed


def platform_request(manifest_platform: str) -> str:
    value = manifest_platform.strip().lower()
    return value if value in {"auto", "native"} else normalize_platform(value)


def candidate_platforms(native: str, requested: str) -> list[str]:
    """Platforms to try, in preference order, for one image."""
    native = normalize_platform(native)
    requested = platform_request(requested)
    if requested == "native":
        return [native]
    if requested != "auto":
        return [requested]

    candidates = [native]
    if settings.execution_emulation_enabled:
        emulated = emulated_platform()
        if emulated not in candidates:
            candidates.append(emulated)
    return candidates


@dataclass(frozen=True)
class QemuAssets:
    platform: str
    binary: str
    binfmt_dir: str
    binfmt_config: str
    handler: str


def qemu_assets(platform: str) -> QemuAssets:
    """Host paths used to register a platform's QEMU handler.

    Only amd64-on-arm64 is implemented today. The mappings are kept here so
    adding another architecture is a single policy change rather than a
    builder/executor special case.
    """
    normalized = normalize_platform(platform)
    if normalized != "linux/amd64":
        raise ValueError(
            f"Emulation for platform {platform!r} is not configured. "
            "The platform currently supports linux/amd64 emulation."
        )
    return QemuAssets(
        platform=normalized,
        binary=settings.execution_emulation_qemu_binary,
        binfmt_dir=settings.execution_emulation_binfmt_dir,
        binfmt_config=settings.execution_emulation_binfmt_config,
        handler="qemu-x86_64",
    )


__all__ = [
    "QemuAssets",
    "allowed_platforms",
    "candidate_platforms",
    "emulated_platform",
    "native_platform",
    "normalize_arch",
    "normalize_platform",
    "platform_request",
    "qemu_assets",
]
