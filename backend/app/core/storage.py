import shutil
from dataclasses import dataclass
from pathlib import Path

from app.core.config import settings


@dataclass(frozen=True)
class DiskStatus:
    path: Path
    free_gb: float
    minimum_gb: int
    ok: bool


def _existing_ancestor(path: Path) -> Path:
    """Return the nearest existing directory.

    Health checks may run before the output directory has been created (for
    example during bootstrap), and ``disk_usage`` requires a real path.
    """
    candidate = path
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    return candidate


def disk_status(
    path: str | Path | None = None,
    minimum_gb: int | None = None,
) -> DiskStatus:
    """Report free space for the filesystem holding the execution store."""
    target = Path(path) if path is not None else Path(settings.output_dir)
    minimum = settings.min_free_disk_gb if minimum_gb is None else minimum_gb
    existing = _existing_ancestor(target)
    free_gb = shutil.disk_usage(existing).free / (1024**3)
    return DiskStatus(
        path=existing,
        free_gb=free_gb,
        minimum_gb=minimum,
        ok=free_gb >= minimum,
    )
