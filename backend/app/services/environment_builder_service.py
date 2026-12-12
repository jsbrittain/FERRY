import hashlib
import logging
import uuid

from sqlalchemy.orm import Session

from app.builders.registry import registry
from app.builders.sandbox import resolve_build_policy
from app.models.analysis_bundle import (
    AnalysisBundle,
    BuildStrategy,
)
from app.models.build_request import BuildRequest, BuildRequestStatus
from app.models.execution_image import ExecutionImage
from app.models.platform_setting import SettingKey
from app.services.bundle_store import get_bundle_store
from app.services.platform_settings_service import get_setting_int

logger = logging.getLogger("services.environment_builder_service")


def resolve_builder_for_bundle(bundle: AnalysisBundle):
    runtime = (
        bundle.execution_environment.runtime if bundle.execution_environment else ""
    )
    return registry.get_for_runtime(runtime)


def get_cached_image(
    db: Session, execution_environment_id: uuid.UUID, dependency_hash: str
) -> ExecutionImage | None:
    return (
        db.query(ExecutionImage)
        .filter(
            ExecutionImage.execution_environment_id == execution_environment_id,
            ExecutionImage.dependency_hash == dependency_hash,
        )
        .first()
    )


def _compute_custom_hash(bundle_path, builder):
    hasher = hashlib.sha256()
    dep_file = bundle_path / builder.default_dependency_filename()
    if dep_file.exists() and dep_file.is_file():
        hasher.update(dep_file.read_bytes())
    dockerfile = bundle_path / "Dockerfile"
    if dockerfile.exists() and dockerfile.is_file():
        hasher.update(dockerfile.read_bytes())
    return hasher.hexdigest()


def ensure_build_request(db: Session, bundle: AnalysisBundle) -> BuildRequest | None:
    builder = resolve_builder_for_bundle(bundle)
    if builder is None:
        runtime = (
            bundle.execution_environment.runtime if bundle.execution_environment else ""
        )
        logger.info(
            "No builder registered for runtime %s — bundle %s will not be built",
            runtime,
            bundle.id,
        )
        return None

    bundle_path = get_bundle_store().get_path(bundle.id)

    if bundle.build_strategy == BuildStrategy.CUSTOM:
        dependency_hash = _compute_custom_hash(bundle_path, builder)
    else:
        dependency_hash = builder.dependency_hash(bundle_path)

    # The runtime is part of the artefact: a runtime replaced under a new
    # version tag must not reuse execution images built from its predecessor.
    # Custom builds start FROM the runtime image too, so they are included.
    identity = builder.runtime_identity(bundle.execution_environment)
    if identity:
        dependency_hash = hashlib.sha256(
            f"{dependency_hash}:{identity}".encode("utf-8")
        ).hexdigest()

    # The build sandbox is part of the artefact. Tightening the policy must not
    # silently reuse an image built under the previous one.
    policy_fingerprint = resolve_build_policy(
        sandbox="sysbox-runc" if builder.identifier() == "nextflow" else "host-daemon"
    ).fingerprint()
    dependency_hash = hashlib.sha256(
        f"{dependency_hash}:{policy_fingerprint}".encode("utf-8")
    ).hexdigest()

    # Always enqueue: even with a cached image the static check has to run, so
    # the worker decides between a cached build and a full one.
    build_request = BuildRequest(
        execution_environment_id=bundle.execution_environment_id,
        analysis_bundle_id=bundle.id,
        dependency_hash=dependency_hash,
        builder_type=builder.identifier(),
        # Recorded on the request so the worker's builder and the worker's
        # stale-work sweep use the same bound.
        timeout_seconds=get_setting_int(
            db, SettingKey.MAX_TASK_DURATION_SECONDS, default=3600
        ),
        status=BuildRequestStatus.PENDING,
    )
    db.add(build_request)
    db.commit()
    db.refresh(build_request)
    return build_request
