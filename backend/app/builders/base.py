from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from app.core.storage import disk_status


@dataclass
class BuildResult:
    success: bool = True
    image_reference: str = ""
    build_log: str = ""
    duration_seconds: float = 0.0
    image_size_bytes: int = 0
    # Resolved platform and digest per declared image. Empty for builders that
    # do not resolve a multi-image set.
    platforms: dict[str, str] = field(default_factory=dict)
    image_digests: dict[str, str] = field(default_factory=dict)
    # Subset of platforms that differ from the build host's native platform.
    emulated_platforms: list[str] = field(default_factory=list)
    # Content digest of the built image (the image ID for locally built
    # images), and the resolved dependency set captured after the build.
    image_digest: str = ""
    resolved_dependencies: dict = field(default_factory=dict)


# How often a running build re-checks free space. A build can transiently
# consume several times the size of the image it produces (measured: a 3 GiB
# intermediate RUN with a 132 MiB final image moved ~1.9 GiB of guest disk), and
# Docker's data root shares a filesystem with PostgreSQL.
BUILD_HEADROOM_CHECK_SECONDS = 2.0


class BuildHeadroomError(RuntimeError):
    """Raised when free disk space falls below the configured floor mid-build."""


def check_build_headroom() -> None:
    """Fail a build that is consuming the filesystem the database lives on.

    The check uses the same floor as worker admission, so a build cannot take
    the guest below the level at which new work is already refused.
    """
    status = disk_status()
    if not status.ok:
        raise BuildHeadroomError(
            f"Build aborted: free disk space fell to {status.free_gb:.1f} GB, "
            f"below the {status.minimum_gb} GB floor. Builds can transiently "
            f"consume several times the final image size; reduce the dependency "
            f"set or free space before retrying."
        )


class EnvironmentBuilder(ABC):
    @abstractmethod
    def identifier(self) -> str: ...

    @abstractmethod
    def dependency_hash(self, bundle_path: Path) -> str: ...

    @abstractmethod
    def default_dependency_filename(self) -> str: ...

    @classmethod
    @abstractmethod
    def get_template_dockerfile(cls) -> Path | None:
        """Template used for institutional builds, or None when the builder
        takes its base from the execution environment's own image."""

    def runtime_identity(self, environment) -> str:
        """Identity of the environment's runtime, mixed into the build cache key.

        The image reference names the runtime version (for example
        ``ferry/python-3.13:3.13.18``), so replacing a runtime invalidates
        cached execution images instead of silently reusing images built from
        its predecessor. A recorded digest is included when present, for
        deployments that pin a registry image by content.
        """
        if environment is None:
            return ""
        return ":".join(
            part
            for part in (
                environment.runtime,
                environment.image_reference,
                getattr(environment, "runtime_digest", "") or "",
            )
            if part
        )

    @abstractmethod
    def build(
        self,
        *,
        bundle_path: Path,
        dockerfile: Path | None,
        base_image: str,
        image_tag: str,
        timeout: int = 3600,
    ) -> BuildResult: ...
