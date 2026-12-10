import logging
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import docker
from docker.errors import DockerException, ImageNotFound
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.analysis_bundle import AnalysisBundle, AnalysisBundleStatus
from app.models.build_request import BuildRequest, BuildRequestStatus
from app.models.execution_image import ExecutionImage
from app.models.execution_request import ExecutionRequest, ExecutionRequestStatus
from app.models.output_set import OutputSet, OutputSetStatus
from app.services.output_service import OUTPUT_ROOT

logger = logging.getLogger("services.retention_service")

LIVE_BUNDLE_STATUSES = (
    AnalysisBundleStatus.SUBMITTED,
    AnalysisBundleStatus.APPROVED_FOR_EXECUTION,
)
LIVE_BUILD_STATUSES = (
    BuildRequestStatus.PENDING,
    BuildRequestStatus.BUILDING,
)


@dataclass
class RetentionReport:
    dry_run: bool
    images: list[str] = field(default_factory=list)
    output_sets: list[str] = field(default_factory=list)
    orphan_paths: list[str] = field(default_factory=list)
    # BuildKit cache is not addressed by ExecutionImage records; it is pruned
    # by age, and this is what that reclaimed.
    build_cache_reclaimed_bytes: int = 0
    errors: list[str] = field(default_factory=list)


def _live_image_ids(db: Session) -> set:
    image_ids = set()
    for (image_id,) in (
        db.query(AnalysisBundle.execution_image_id)
        .filter(
            AnalysisBundle.execution_image_id.isnot(None),
            AnalysisBundle.status.in_(LIVE_BUNDLE_STATUSES),
        )
        .all()
    ):
        image_ids.add(image_id)
    for (image_id,) in (
        db.query(BuildRequest.execution_image_id)
        .filter(
            BuildRequest.execution_image_id.isnot(None),
            BuildRequest.status.in_(LIVE_BUILD_STATUSES),
        )
        .all()
    ):
        image_ids.add(image_id)
    # An execution can still need the image after its bundle has been
    # superseded or rejected; protect the image until the request terminates.
    for (image_id,) in (
        db.query(AnalysisBundle.execution_image_id)
        .join(
            ExecutionRequest, ExecutionRequest.analysis_bundle_id == AnalysisBundle.id
        )
        .filter(
            AnalysisBundle.execution_image_id.isnot(None),
            ExecutionRequest.status.in_(
                [
                    ExecutionRequestStatus.PENDING,
                    ExecutionRequestStatus.RUNNING,
                    ExecutionRequestStatus.CANCELLING,
                ]
            ),
        )
        .all()
    ):
        image_ids.add(image_id)
    return image_ids


def select_images(db: Session) -> list[ExecutionImage]:
    """Return images with no live bundle or build reference."""
    live = _live_image_ids(db)
    return [
        image
        for image in db.query(ExecutionImage).order_by(ExecutionImage.created_at)
        if image.id not in live
    ]


def _retention_cutoff(now: datetime, days: int) -> datetime:
    return now - timedelta(days=days)


def select_output_sets(
    db: Session,
    now: datetime | None = None,
) -> list[OutputSet]:
    """Return released/rejected output sets whose working files have expired."""
    now = now or datetime.now(timezone.utc)
    cutoff = _retention_cutoff(now, settings.gc_output_retention_days)
    candidates = []
    for output_set in db.query(OutputSet).all():
        if output_set.status is OutputSetStatus.RELEASED:
            decided_at = output_set.released_at
        elif output_set.status is OutputSetStatus.REJECTED:
            decided_at = output_set.rejected_at
        else:
            continue
        if decided_at is None or decided_at > cutoff:
            continue
        if not (OUTPUT_ROOT / str(output_set.execution_request_id)).is_dir():
            continue
        candidates.append(output_set)
    return candidates


def select_orphan_paths(
    db: Session,
    now: datetime | None = None,
) -> list[Path]:
    """Return unreferenced output/staging directories past their grace period."""
    if not OUTPUT_ROOT.is_dir():
        return []
    now = now or datetime.now(timezone.utc)
    cutoff = now.timestamp() - settings.gc_orphan_grace_hours * 3600
    request_ids = {str(request_id) for (request_id,) in db.query(ExecutionRequest.id)}
    orphans = []
    for child in OUTPUT_ROOT.iterdir():
        if not child.is_dir():
            continue
        if child.stat().st_mtime > cutoff:
            continue
        is_staging = child.name.startswith(".") and child.name.endswith(".partial")
        if is_staging or child.name not in request_ids:
            orphans.append(child)
    return orphans


def _remove_image(db: Session, image: ExecutionImage, client) -> None:
    try:
        client.images.remove(image.image_reference, force=True)
    except ImageNotFound:
        pass
    except DockerException as exc:
        raise RuntimeError(
            f"could not remove Docker image {image.image_reference}: {exc}"
        )

    # Remove stale references before deleting the row. Live references protect
    # the image, so every remaining reference is terminal or draft-only.
    db.query(AnalysisBundle).filter(
        AnalysisBundle.execution_image_id == image.id,
        ~AnalysisBundle.status.in_(LIVE_BUNDLE_STATUSES),
    ).update({AnalysisBundle.execution_image_id: None}, synchronize_session=False)
    db.query(BuildRequest).filter(
        BuildRequest.execution_image_id == image.id,
        ~BuildRequest.status.in_(LIVE_BUILD_STATUSES),
    ).update({BuildRequest.execution_image_id: None}, synchronize_session=False)
    db.delete(image)


def prune_build_cache(client, retention_hours: int) -> int:
    """Prune BuildKit cache older than the retention window.

    Returns the reclaimed bytes. Cache belongs to no execution image, so image
    GC never touches it; without this it grows for the life of the host.
    """
    if retention_hours <= 0:
        return 0
    result = client.api.prune_builds(
        filters={"until": f"{retention_hours}h"},
    )
    return int((result or {}).get("SpaceReclaimed", 0) or 0)


def run_gc(
    db: Session,
    *,
    dry_run: bool = True,
    docker_client=None,
    now: datetime | None = None,
) -> RetentionReport:
    """Select and optionally remove expired working artefacts.

    Release packages are never removed. Output Set and Output rows remain as
    governance records after their working directory is deleted.
    """
    report = RetentionReport(dry_run=dry_run)
    images = select_images(db)
    output_sets = select_output_sets(db, now=now)
    orphans = select_orphan_paths(db, now=now)

    report.images = [image.image_reference for image in images]
    report.output_sets = [str(output_set.id) for output_set in output_sets]
    report.orphan_paths = [str(path) for path in orphans]

    if dry_run:
        return report

    client = docker_client or docker.from_env()
    for image in images:
        try:
            _remove_image(db, image, client)
            db.commit()
        except Exception as exc:
            db.rollback()
            report.errors.append(str(exc))
            logger.warning("Image GC failed for %s: %s", image.image_reference, exc)

    for output_set in output_sets:
        path = OUTPUT_ROOT / str(output_set.execution_request_id)
        if output_set.status is OutputSetStatus.RELEASED and (
            not output_set.release_package_path
            or not Path(output_set.release_package_path).is_file()
        ):
            report.errors.append(
                f"kept output {output_set.id}: release package is missing"
            )
            continue
        try:
            shutil.rmtree(path)
        except OSError as exc:
            report.errors.append(f"could not remove {path}: {exc}")

    for path in orphans:
        try:
            shutil.rmtree(path)
        except OSError as exc:
            report.errors.append(f"could not remove {path}: {exc}")

    try:
        report.build_cache_reclaimed_bytes = prune_build_cache(
            client, settings.gc_build_cache_retention_hours
        )
    except Exception as exc:
        report.errors.append(f"build cache prune failed: {exc}")
        logger.warning("Build cache prune failed: %s", exc)

    return report
