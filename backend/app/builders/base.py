from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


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
