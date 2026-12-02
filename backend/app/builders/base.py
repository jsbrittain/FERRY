from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass
class BuildResult:
    success: bool = True
    image_reference: str = ""
    build_log: str = ""
    duration_seconds: float = 0.0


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
        """Content identity of the environment's runtime.

        Mixed into the build cache key by the caller. Empty when the base image
        does not define the environment (for Python, dependencies live in the
        bundle, so the bundle hash is the whole key).
        """
        return ""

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
