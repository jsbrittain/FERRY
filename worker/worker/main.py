import json
import logging
import os
import signal
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import docker
from docker.errors import DockerException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.builders.registry import registry as builder_registry
from app.builders.sandbox import resolve_build_policy
from app.core.config import settings
from app.core.logging import configure_logging
from app.core.storage import disk_status
from app.db.session import SessionLocal
from app.execution.base import CancelledError
from app.execution.command import (
    build_check_command,
    build_command,
    bundle_params_file,
    container_env,
)
from app.execution.docker import DockerExecutor
from app.execution.profiles import profile_for
from app.models.analysis_bundle import (
    AnalysisBundle,
    AnalysisBundleBuildStatus,
    AnalysisBundleStatus,
    BuildStrategy,
    BundleCheckStatus,
)
from app.models.audit_event import SYSTEM_USER_ID, WORKER_USER_ID, AuditEventType
from app.models.build_request import BuildRequest, BuildRequestStatus
from app.models.execution_environment import ExecutionEnvironment
from app.models.execution_image import ExecutionImage
from app.models.execution_request import (
    ExecutionRequest,
    ExecutionRequestStatus,
)
from app.models.platform_setting import SettingKey
from app.providers.registry import registry
from app.providers.types import ProviderType
from app.schemas.analysis_bundle import Interpreter
from app.services.audit_service import create_audit_event
from app.services.bundle_store import get_bundle_store
from app.services.data_access_service import (
    DataAccessRevokedError,
    assert_bundle_resources_allocated,
)
from app.services.execution_request_service import create_execution_request
from app.services.notification_triggers import notify_bundle_returned
from app.services.output_set_service import (
    ensure_output_set,
)
from app.services.output_set_service import (
    register_output as register_set_output,
)
from app.services.output_policy_service import evaluate_output_set
from app.services.platform_settings_service import get_setting_bool
from app.services.runtime_digest_service import refresh_runtime_digests
from app.services.scratch_service import ScratchClient, ScratchError

configure_logging(settings.log_level)
logger = logging.getLogger("worker")

OUTPUT_ROOT = Path(settings.output_dir)
ANALYSIS_ROOT = (
    Path(settings.analysis_bundle_root)
    if settings.analysis_bundle_root
    else Path("/app/examples/analyses")
)
DATA_ROOT = Path(settings.data_root)
POLL_INTERVAL = 5
BACKOFF_MAX = 60
# Work that stops reporting progress is interrupted by the worker, not left for
# a human to find: requeued once, failed on the second interruption.
MAX_WORK_ATTEMPTS = 2
RECOVERY_GRACE_SECONDS = 300

_shutdown_requested = False
_disk_low_logged = False
_build_paused_logged = False
# Runtime images are rebuilt under an unchanged tag by bootstrap/upgrade; the
# digest has to be re-read so the build cache key notices. Throttled because
# it costs one Docker inspect per environment.
DIGEST_REFRESH_SECONDS = 60
_last_digest_refresh = 0.0


def _handle_signal(signum, frame):
    global _shutdown_requested
    logger.info("Received signal %d, shutting down after current iteration", signum)
    _shutdown_requested = True


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def get_pending_builds(db: Session) -> list[BuildRequest]:
    return (
        db.query(BuildRequest)
        .filter(BuildRequest.status == BuildRequestStatus.PENDING)
        .order_by(BuildRequest.created_at)
        .all()
    )


def get_pending_requests(db: Session) -> list[ExecutionRequest]:
    return (
        db.query(ExecutionRequest)
        .filter(ExecutionRequest.status == ExecutionRequestStatus.PENDING)
        .order_by(ExecutionRequest.created_at)
        .all()
    )


def transition_to(
    db: Session,
    request: ExecutionRequest,
    status: ExecutionRequestStatus,
    reason: str | None = None,
) -> None:
    request.status = status
    db.commit()
    db.refresh(request)
    msg = f"Request {request.id} \u2192 {status.value}"
    if reason:
        msg += f" ({reason})"
    logger.info(msg)


def build_transition_to(
    db: Session,
    build: BuildRequest,
    status: BuildRequestStatus,
    reason: str | None = None,
) -> None:
    build.status = status
    if reason:
        build.error_message = reason
    db.commit()
    db.refresh(build)
    msg = f"Build {build.id} \u2192 {status.value}"
    if reason:
        msg += f" ({reason})"
    logger.info(msg)


def resolve_mounts(
    bundle: AnalysisBundle,
    db: Session,
) -> list[tuple[str, str, bool]]:
    mounts = []
    for dr in bundle.data_resources:
        try:
            provider_type = ProviderType(dr.provider_type)
        except ValueError:
            logger.warning("Unknown provider type: %s", dr.provider_type)
            continue
        provider = registry.get(provider_type)
        runtime = provider.prepare_runtime(dr.endpoint)
        for mount in runtime.mounts:
            mount_path = Path(mount.source).resolve()
            data_root_resolved = DATA_ROOT.resolve()
            if not str(mount_path).startswith(str(data_root_resolved)):
                raise ValueError(
                    f"Mount source {mount.source} escapes data root {DATA_ROOT}"
                )
            host_source = str(mount_path)
            target = f"/data/{dr.alias}"
            if not mount_path.is_dir():
                target = os.path.join(target, mount_path.name)
            mounts.append((host_source, target, mount.read_only))
    return mounts


def _auto_create_execution_request(db: Session, bundle: AnalysisBundle) -> None:
    """Create an initial ExecutionRequest when an approved bundle's
    execution environment is ready and auto-execution is enabled.

    This is triggered by the "environment ready" lifecycle event regardless
    of whether that came from a new build or a cached image.

    Subsequent (manual) execution requests use the existing workflow and
    are not affected by this function — they use the requester's own user
    ID rather than WORKER_USER_ID.
    """
    if not get_setting_bool(db, SettingKey.AUTO_EXECUTE_APPROVED_BUNDLES, default=True):
        return
    create_execution_request(
        db,
        data={"analysis_bundle_id": bundle.id},
        project_id=bundle.project_id,
        requested_by_id=WORKER_USER_ID,
    )


def get_bundles_ready_for_execution(db: Session) -> list[AnalysisBundle]:
    """Return approved bundles whose execution environment is ready but
    that have not yet had an automatic execution request created by the
    worker.

    The check uses ``requested_by_id == WORKER_USER_ID`` so that only the
    automatic initial execution is tracked.  Researchers can still create
    additional manual executions using their own user ID.
    """
    worker_executed_subq = (
        select(ExecutionRequest.analysis_bundle_id)
        .where(ExecutionRequest.requested_by_id == WORKER_USER_ID)
        .distinct()
    )
    return (
        db.query(AnalysisBundle)
        .filter(
            AnalysisBundle.status == AnalysisBundleStatus.APPROVED_FOR_EXECUTION,
            AnalysisBundle.build_status == AnalysisBundleBuildStatus.ENVIRONMENT_READY,
            AnalysisBundle.execution_image_id.isnot(None),
            ~AnalysisBundle.id.in_(worker_executed_subq),
        )
        .all()
    )


def _remove_image_reference(image_reference: str) -> None:
    try:
        docker.from_env().images.remove(image_reference, force=True)
    except DockerException as exc:
        logger.warning(
            "Could not remove rejected build image %s: %s", image_reference, exc
        )


def _image_size_error(size_bytes: int, limit_mb: int) -> str | None:
    if not size_bytes:
        return None
    if size_bytes <= limit_mb * 1024 * 1024:
        return None
    return (
        f"Built image is {size_bytes} bytes, above the platform limit of {limit_mb} MB."
    )


def _return_bundle_to_draft(
    db: Session, bundle: AnalysisBundle, *, reason: str, detail: str
) -> None:
    """Send a submission back to the researcher when it cannot enter review.

    Not a rejection: rejection is a moderator's decision. Nothing here was
    reviewed, so the bundle simply returns to draft with the reason attached.
    """
    bundle.status = AnalysisBundleStatus.DRAFT
    db.commit()
    create_audit_event(
        db,
        event_type=AuditEventType.BUNDLE_RETURNED,
        actor_id=SYSTEM_USER_ID,
        project_id=bundle.project_id,
        resource_type="analysis_bundle",
        resource_id=bundle.id,
        metadata={"reason": reason, "detail": detail[:1000]},
    )
    try:
        notify_bundle_returned(db, bundle, reason=reason, detail=detail)
    except Exception:
        logger.exception("Return notification failed for bundle %s", bundle.id)
    db.commit()
    logger.info("Bundle %s returned to draft (%s)", bundle.id, reason)


def _compare_resolved_containers(stdout: str, declared: list[str]) -> str | None:
    """Fail when the workflow resolves containers the bundle does not declare."""
    try:
        data = json.loads(stdout)
    except (json.JSONDecodeError, TypeError):
        return None

    resolved = {
        process.get("container")
        for process in data.get("processes", [])
        if isinstance(process, dict) and process.get("container")
    }
    missing = sorted(resolved - set(declared))
    if missing:
        return (
            "the workflow resolves container images that ferry.yml does not "
            "declare: " + ", ".join(missing)
        )
    return None


MAX_CHECK_SECONDS = 600


def resolve_analysis_dir(bundle: AnalysisBundle) -> Path:
    """Return the bundle store directory, rejecting any path escape."""
    base = ANALYSIS_ROOT.resolve()
    relative = bundle.source_path or str(bundle.id)
    candidate = (base / relative).resolve()
    if not candidate.is_relative_to(base):
        raise ValueError(
            f"Analysis source path escapes the bundle store: {bundle.source_path}"
        )
    return candidate


def _run_static_check(
    db: Session,
    bundle: AnalysisBundle,
    env: ExecutionEnvironment,
    image: str,
    timeout_seconds: int,
) -> tuple[bool, str]:
    """Check that the bundle assembles. Never executes the analysis."""
    interpreter = Interpreter(bundle.interpreter or "python")
    try:
        analysis_dir = resolve_analysis_dir(bundle)
    except ValueError as exc:
        return False, str(exc)
    command = build_check_command(
        interpreter=interpreter,
        entrypoint=bundle.entrypoint,
        params_file=bundle_params_file(analysis_dir),
    )
    profile = profile_for(env.runtime)
    timeout = min(timeout_seconds, MAX_CHECK_SECONDS)

    try:
        with tempfile.TemporaryDirectory(prefix="ferry-check-") as out:
            result = DockerExecutor().run(
                image=image,
                analysis_dir=analysis_dir,
                command=command,
                mounts=[],
                output_dir=Path(out),
                timeout=timeout,
                env=container_env(interpreter),
                network_enabled=False,
                runtime=profile.runtime,
                user=profile.user,
                pids_limit=profile.pids_limit,
            )
    except Exception as e:  # noqa: BLE001 - reported to the researcher
        return False, f"check could not run: {e}"

    log = "\n".join(
        part for part in (result.stdout.strip(), result.stderr.strip()) if part
    )
    if result.exit_code != 0:
        return False, log or f"check exited {result.exit_code}"

    if interpreter is Interpreter.NEXTFLOW:
        problem = _compare_resolved_containers(result.stdout, bundle.images or [])
        if problem:
            return False, f"{problem}\n\n{log}".strip()
    return True, log


def _finalise_build(
    db: Session,
    build: BuildRequest,
    bundle: AnalysisBundle,
    env: ExecutionEnvironment,
    *,
    image_reference: str,
    image_id,
) -> None:
    """Record the image, run the static check, then either ready or return."""
    bundle.execution_image_id = image_id
    build.execution_image_id = image_id
    bundle.check_status = BundleCheckStatus.PENDING
    db.commit()

    passed, check_log = _run_static_check(
        db, bundle, env, image_reference, build.timeout_seconds
    )
    bundle.check_log = check_log
    bundle.build_status = AnalysisBundleBuildStatus.ENVIRONMENT_READY
    build.log = (
        f"{build.log}\n\n[check] {'PASSED' if passed else 'FAILED'}\n{check_log}"
    )
    db.commit()

    if not passed:
        bundle.check_status = BundleCheckStatus.FAILED
        db.commit()
        _return_bundle_to_draft(db, bundle, reason="check_failed", detail=check_log)
        build_transition_to(db, build, BuildRequestStatus.COMPLETED, "check failed")
        return

    bundle.check_status = BundleCheckStatus.PASSED
    db.commit()
    build_transition_to(db, build, BuildRequestStatus.COMPLETED)


def _append_log(log: str, line: str) -> str:
    return f"{log}\n{line}" if log else line


def _interrupted_reason(*, startup: bool) -> str:
    if startup:
        return "the worker restarted while this was running"
    return "it stopped reporting progress before its timeout elapsed"


def _interrupt_build(db: Session, build: BuildRequest, *, startup: bool) -> None:
    """Requeue a build left running, or fail it when it keeps dying.

    Without this, a build interrupted by a worker restart stays BUILDING
    forever: the poll loop only selects PENDING work, so nothing retries it and
    the bundle remains Submitted with no way for the researcher to act.
    """
    ts = _timestamp()
    reason = _interrupted_reason(startup=startup)
    build.attempts += 1
    bundle = db.get(AnalysisBundle, build.analysis_bundle_id)

    if build.attempts >= MAX_WORK_ATTEMPTS:
        detail = (
            f"Build interrupted ({reason}) for the second time; not retrying. "
            "Submit the bundle again to retry."
        )
        build.log = _append_log(build.log, f"[{ts}] BUILD FAILED: {detail}")
        if bundle is not None:
            bundle.build_status = AnalysisBundleBuildStatus.ENVIRONMENT_BUILD_FAILED
            bundle.build_error = detail
            db.commit()
            _return_bundle_to_draft(db, bundle, reason="build_failed", detail=detail)
        build_transition_to(db, build, BuildRequestStatus.FAILED, detail)
        return

    build.log = _append_log(
        build.log,
        f"[{ts}] BUILD INTERRUPTED: {reason}; requeued (attempt {build.attempts + 1})",
    )
    if bundle is not None:
        bundle.build_status = AnalysisBundleBuildStatus.ENVIRONMENT_NOT_BUILT
        bundle.check_status = BundleCheckStatus.NOT_CHECKED
    db.commit()
    build_transition_to(db, build, BuildRequestStatus.PENDING, "interrupted; requeued")


def _interrupt_execution(
    db: Session, request: ExecutionRequest, *, startup: bool
) -> None:
    """Requeue an execution left running, or fail it when it keeps dying."""
    ts = _timestamp()
    reason = _interrupted_reason(startup=startup)
    request.attempts += 1
    if settings.execution_scratch_enabled:
        try:
            ScratchClient().release(str(request.id))
        except ScratchError as exc:
            logger.warning(
                "Could not release interrupted scratch allocation %s: %s",
                request.id,
                exc,
            )

    if request.attempts >= MAX_WORK_ATTEMPTS:
        detail = f"Execution interrupted ({reason}) for the second time; not retrying."
        request.log = _append_log(request.log, f"[{ts}] EXECUTION FAILED: {detail}")
        transition_to(db, request, ExecutionRequestStatus.FAILED, detail)
        return

    request.log = _append_log(
        request.log,
        f"[{ts}] EXECUTION INTERRUPTED: {reason}; "
        f"requeued (attempt {request.attempts + 1})",
    )
    transition_to(db, request, ExecutionRequestStatus.PENDING, "interrupted; requeued")


def recover_interrupted_work(db: Session) -> None:
    """Repair work a previous worker process left in progress at startup."""
    for build in (
        db.query(BuildRequest)
        .filter(BuildRequest.status == BuildRequestStatus.BUILDING)
        .order_by(BuildRequest.created_at)
        .all()
    ):
        logger.warning("Recovering interrupted build %s", build.id)
        _interrupt_build(db, build, startup=True)

    for request in (
        db.query(ExecutionRequest)
        .filter(ExecutionRequest.status == ExecutionRequestStatus.RUNNING)
        .order_by(ExecutionRequest.created_at)
        .all()
    ):
        logger.warning("Recovering interrupted execution %s", request.id)
        _interrupt_execution(db, request, startup=True)

    # A cancellation interrupted mid-flight is still a cancellation.
    for request in (
        db.query(ExecutionRequest)
        .filter(ExecutionRequest.status == ExecutionRequestStatus.CANCELLING)
        .all()
    ):
        logger.warning("Completing interrupted cancellation %s", request.id)
        request.log = _append_log(
            request.log,
            f"[{_timestamp()}] Cancellation completed after worker restart",
        )
        transition_to(db, request, ExecutionRequestStatus.CANCELLED, "worker restarted")


def reconcile_scratch(db: Session) -> None:
    """Release scratch allocations that no live execution can own.

    A worker restart can leave allocations behind. Interrupted executions are
    requeued or failed first; this sweep clears any remaining allocations whose
    execution request is terminal or no longer exists.
    """
    if not settings.execution_scratch_enabled:
        return
    try:
        allocations = ScratchClient().list_allocations()
    except ScratchError as exc:
        logger.warning("Could not reconcile scratch allocations: %s", exc)
        return

    live_ids = {
        str(request_id)
        for (request_id,) in db.query(ExecutionRequest.id).filter(
            ExecutionRequest.status.in_(
                [
                    ExecutionRequestStatus.PENDING,
                    ExecutionRequestStatus.RUNNING,
                    ExecutionRequestStatus.CANCELLING,
                ]
            )
        )
    }
    client = ScratchClient()
    for allocation in allocations:
        request_id = str(allocation.get("id", ""))
        if not request_id or request_id in live_ids:
            continue
        try:
            client.release(request_id)
            logger.info("Released orphaned scratch allocation %s", request_id)
        except ScratchError as exc:
            logger.warning(
                "Could not release scratch allocation %s: %s", request_id, exc
            )


def sweep_stale_work(db: Session) -> None:
    """Interrupt work that outlived its own timeout while the worker stayed up.

    A builder or executor that hangs past its timeout is indistinguishable from
    one that is merely slow, except by the clock. The bound is the timeout the
    work was given, plus a grace period.
    """
    now = datetime.now(timezone.utc)

    for build in (
        db.query(BuildRequest)
        .filter(BuildRequest.status == BuildRequestStatus.BUILDING)
        .all()
    ):
        if build.updated_at is None:
            continue
        limit = timedelta(seconds=build.timeout_seconds + RECOVERY_GRACE_SECONDS)
        if now - build.updated_at > limit:
            logger.warning("Build %s outlived its timeout; interrupting", build.id)
            _interrupt_build(db, build, startup=False)

    for request in (
        db.query(ExecutionRequest)
        .filter(ExecutionRequest.status == ExecutionRequestStatus.RUNNING)
        .all()
    ):
        if request.updated_at is None:
            continue
        limit = timedelta(seconds=request.timeout_seconds + RECOVERY_GRACE_SECONDS)
        if now - request.updated_at > limit:
            logger.warning(
                "Execution %s outlived its timeout; interrupting", request.id
            )
            _interrupt_execution(db, request, startup=False)


def process_build(db: Session, build: BuildRequest) -> None:
    # NOTE: bundle.build_status mirrors the BuildRequest lifecycle.
    # Environment preparation is owned by BuildRequest, not AnalysisBundle.
    # The build_status field is retained for backwards compatibility and
    # is expected to be removed in a future governance refactor.
    ts = _timestamp()
    bundle = db.get(AnalysisBundle, build.analysis_bundle_id)
    if bundle is None:
        build.log = (
            f"[{ts}] BUILD FAILED: bundle not found (id={build.analysis_bundle_id})"
        )
        build_transition_to(db, build, BuildRequestStatus.FAILED, "bundle not found")
        return

    env = db.get(ExecutionEnvironment, build.execution_environment_id)
    if env is None:
        build.log = (
            f"[{ts}] BUILD FAILED: execution environment not found "
            f"(id={build.execution_environment_id})"
        )
        build_transition_to(
            db, build, BuildRequestStatus.FAILED, "environment not found"
        )
        return

    builder = builder_registry.get_for_runtime(env.runtime)
    if builder is None:
        build.log = (
            f"[{ts}] BUILD FAILED: no builder registered for runtime '{env.runtime}'"
        )
        build_transition_to(
            db, build, BuildRequestStatus.FAILED, "no builder for runtime"
        )
        _return_bundle_to_draft(db, bundle, reason="build_failed", detail=build.log)
        return

    bundle_path = get_bundle_store().get_path(bundle.id)
    if not bundle_path.is_dir():
        build.log = (
            f"[{ts}] BUILD FAILED: bundle directory not found (bundle_id={bundle.id})"
        )
        build_transition_to(
            db, build, BuildRequestStatus.FAILED, "bundle directory not found"
        )
        _return_bundle_to_draft(db, bundle, reason="build_failed", detail=build.log)
        return

    tag = f"{settings.image_registry_prefix}/{env.runtime}:{build.dependency_hash[:16]}"

    existing = (
        db.query(ExecutionImage)
        .filter(
            ExecutionImage.execution_environment_id == build.execution_environment_id,
            ExecutionImage.dependency_hash == build.dependency_hash,
        )
        .first()
    )
    if existing is not None:
        size_bytes = existing.size_bytes
        if not size_bytes:
            try:
                size_bytes = int(
                    docker.from_env()
                    .images.get(existing.image_reference)
                    .attrs.get("Size", 0)
                )
                existing.size_bytes = size_bytes
                db.commit()
            except DockerException:
                size_bytes = 0
        detail = _image_size_error(size_bytes, settings.max_build_image_mb)
        if detail is not None:
            build.log = f"[{ts}] BUILD FAILED: {detail}"
            bundle.build_status = AnalysisBundleBuildStatus.ENVIRONMENT_BUILD_FAILED
            bundle.build_error = detail
            db.commit()
            build_transition_to(db, build, BuildRequestStatus.FAILED, detail)
            _return_bundle_to_draft(db, bundle, reason="build_failed", detail=detail)
            return
        log = (
            f"[{ts}] BUILD CACHE HIT\n"
            f"[build] builder={build.builder_type} runtime={env.runtime}\n"
            f"[build] hash={build.dependency_hash}\n"
            f"[build] existing image: {existing.image_reference}\n"
            f"[build] Using cached execution image (id={existing.id})"
        )
        build.log = log
        db.commit()
        _finalise_build(
            db,
            build,
            bundle,
            env,
            image_reference=existing.image_reference,
            image_id=existing.id,
        )
        return

    policy = resolve_build_policy(
        sandbox="sysbox-runc" if build.builder_type == "nextflow" else "host-daemon"
    )
    # Record the environment the build actually runs in. This is provenance:
    # the worker's settings, not the request's, are authoritative. A cache hit
    # returns above without claiming a policy it did not apply.
    build.build_policy = policy.describe()
    db.commit()

    build_start = _timestamp()
    preamble = (
        f"[{build_start}] BUILD STARTED\n"
        f"[build] builder={build.builder_type} runtime={env.runtime}\n"
        f"[build] hash={build.dependency_hash}\n"
        f"[build] base_image={env.image_reference}\n"
        f"[build] image_tag={tag}\n"
        f"[build] bundle_path={bundle_path}\n"
        f"[build] sandbox={policy.sandbox} network={policy.network_mode} "
        f"limits_applied={policy.limits_applied}"
    )

    bundle.build_status = AnalysisBundleBuildStatus.ENVIRONMENT_BUILDING
    build_transition_to(db, build, BuildRequestStatus.BUILDING)

    if bundle.build_strategy == BuildStrategy.CUSTOM:
        dockerfile = bundle_path / "Dockerfile"
    else:
        dockerfile = builder.get_template_dockerfile()

    try:
        result = builder.build(
            bundle_path=bundle_path,
            dockerfile=dockerfile,
            base_image=env.image_reference,
            image_tag=tag,
            timeout=build.timeout_seconds,
        )
    except Exception as e:
        build_end = _timestamp()
        build.log = f"{preamble}\n[{build_end}] BUILD FAILED (exception): {e}"
        bundle.build_status = AnalysisBundleBuildStatus.ENVIRONMENT_BUILD_FAILED
        bundle.build_error = str(e)
        db.commit()
        build_transition_to(db, build, BuildRequestStatus.FAILED, str(e))
        _return_bundle_to_draft(db, bundle, reason="build_failed", detail=str(e))
        return

    build_end = _timestamp()
    if not result.success:
        build.log = (
            f"{preamble}\n"
            f"[{build_end}] BUILD FAILED (duration={result.duration_seconds:.1f}s)\n"
            f"{result.build_log}"
        )
        bundle.build_status = AnalysisBundleBuildStatus.ENVIRONMENT_BUILD_FAILED
        bundle.build_error = result.build_log
        db.commit()
        build_transition_to(db, build, BuildRequestStatus.FAILED, result.build_log)
        _return_bundle_to_draft(
            db, bundle, reason="build_failed", detail=result.build_log
        )
        return

    detail = _image_size_error(result.image_size_bytes, settings.max_build_image_mb)
    if detail is not None:
        _remove_image_reference(result.image_reference)
        build.log = f"{preamble}\n[{build_end}] BUILD FAILED: {detail}"
        bundle.build_status = AnalysisBundleBuildStatus.ENVIRONMENT_BUILD_FAILED
        bundle.build_error = detail
        db.commit()
        build_transition_to(db, build, BuildRequestStatus.FAILED, detail)
        _return_bundle_to_draft(db, bundle, reason="build_failed", detail=detail)
        return

    cached = (
        db.query(ExecutionImage)
        .filter(
            ExecutionImage.execution_environment_id == build.execution_environment_id,
            ExecutionImage.dependency_hash == build.dependency_hash,
        )
        .first()
    )
    if cached is None:
        cached = ExecutionImage(
            execution_environment_id=build.execution_environment_id,
            dependency_hash=build.dependency_hash,
            image_reference=result.image_reference,
            builder_type=build.builder_type,
            build_log=result.build_log,
            size_bytes=result.image_size_bytes,
            platforms=result.platforms,
            image_digests=result.image_digests,
            emulated_platforms=result.emulated_platforms,
            image_digest=result.image_digest,
            resolved_dependencies=result.resolved_dependencies,
        )
        db.add(cached)
        db.flush()
    else:
        cached.image_reference = result.image_reference
        cached.builder_type = build.builder_type
        cached.build_log = result.build_log
        cached.size_bytes = result.image_size_bytes
        cached.platforms = result.platforms
        cached.image_digests = result.image_digests
        cached.emulated_platforms = result.emulated_platforms
        cached.image_digest = result.image_digest
        cached.resolved_dependencies = result.resolved_dependencies

    ref = result.image_reference
    build.log = (
        f"{preamble}\n"
        f"[{build_end}] BUILD COMPLETED (duration={result.duration_seconds:.1f}s)\n"
        f"{result.build_log}\n"
        f"[build] Result image: {ref}"
    )
    db.commit()
    _finalise_build(
        db,
        build,
        bundle,
        env,
        image_reference=ref,
        image_id=cached.id,
    )


# ---------------------------------------------------------------------------
# Institutional execution orchestration
# ---------------------------------------------------------------------------


def _emit_execution_event(
    db: Session,
    event_type: AuditEventType,
    request: ExecutionRequest,
    metadata: dict | None = None,
) -> None:
    create_audit_event(
        db,
        event_type=event_type,
        actor_id=WORKER_USER_ID,
        project_id=request.project_id,
        resource_type="execution_request",
        resource_id=request.id,
        metadata=metadata or {},
    )


def execute_request(db: Session, request: ExecutionRequest) -> None:
    ts = _timestamp()
    bundle = db.get(AnalysisBundle, request.analysis_bundle_id)
    if bundle is None:
        request.log = (
            f"[{ts}] EXECUTION FAILED: bundle not found "
            f"(id={request.analysis_bundle_id})"
        )
        db.commit()
        _emit_execution_event(
            db,
            AuditEventType.EXECUTION_FAILED,
            request,
            {"failure_reason": "bundle not found"},
        )
        transition_to(db, request, ExecutionRequestStatus.FAILED, "bundle not found")
        return

    if bundle.execution_environment_id is None:
        request.log = f"[{ts}] EXECUTION FAILED: no execution environment configured"
        db.commit()
        _emit_execution_event(
            db,
            AuditEventType.EXECUTION_FAILED,
            request,
            {"failure_reason": "no execution environment configured"},
        )
        transition_to(
            db,
            request,
            ExecutionRequestStatus.FAILED,
            "no execution environment configured",
        )
        return

    env = db.get(ExecutionEnvironment, bundle.execution_environment_id)
    if env is None:
        request.log = f"[{ts}] EXECUTION FAILED: environment not found"
        db.commit()
        _emit_execution_event(
            db,
            AuditEventType.EXECUTION_FAILED,
            request,
            {"failure_reason": "environment not found"},
        )
        transition_to(
            db, request, ExecutionRequestStatus.FAILED, "environment not found"
        )
        return

    image = (
        bundle.execution_image.image_reference
        if bundle.execution_image
        else env.image_reference
    )
    if not image:
        request.log = f"[{ts}] EXECUTION FAILED: no image reference"
        db.commit()
        _emit_execution_event(
            db,
            AuditEventType.EXECUTION_FAILED,
            request,
            {"failure_reason": "no image reference"},
        )
        transition_to(db, request, ExecutionRequestStatus.FAILED, "no image reference")
        return

    expected_digest = getattr(bundle.execution_image, "image_digest", "") or ""
    if expected_digest:
        try:
            actual_digest = docker.from_env().images.get(image).id
        except DockerException as exc:
            detail = f"cannot inspect execution image {image}: {exc}"
            request.log = f"{ts} EXECUTION FAILED: {detail}"
            db.commit()
            _emit_execution_event(
                db,
                AuditEventType.EXECUTION_FAILED,
                request,
                {"failure_reason": "image_unavailable", "detail": str(exc)},
            )
            transition_to(db, request, ExecutionRequestStatus.FAILED, detail)
            return
        if actual_digest != expected_digest:
            detail = (
                f"image digest mismatch: approved {expected_digest}, "
                f"found {actual_digest}"
            )
            request.log = f"{ts} EXECUTION FAILED: {detail}"
            db.commit()
            _emit_execution_event(
                db,
                AuditEventType.EXECUTION_FAILED,
                request,
                {
                    "failure_reason": "image_digest_mismatch",
                    "expected": expected_digest,
                    "actual": actual_digest,
                },
            )
            transition_to(db, request, ExecutionRequestStatus.FAILED, detail)
            return

    try:
        assert_bundle_resources_allocated(db, bundle)
    except DataAccessRevokedError as exc:
        detail = str(exc)
        request.log = f"{ts} EXECUTION FAILED: {detail}"
        db.commit()
        _emit_execution_event(
            db,
            AuditEventType.EXECUTION_FAILED,
            request,
            {"failure_reason": "data_access_revoked", "detail": detail},
        )
        transition_to(db, request, ExecutionRequestStatus.FAILED, detail)
        return

    try:
        analysis_dir = resolve_analysis_dir(bundle)
    except ValueError as exc:
        request.log = f"{ts} EXECUTION FAILED: {exc}"
        db.commit()
        _emit_execution_event(
            db, AuditEventType.EXECUTION_FAILED, request, {"failure_reason": str(exc)}
        )
        transition_to(db, request, ExecutionRequestStatus.FAILED, str(exc))
        return
    if not analysis_dir.is_dir():
        request.log = (
            f"[{ts}] EXECUTION FAILED: analysis directory not found: {analysis_dir}"
        )
        db.commit()
        _emit_execution_event(
            db,
            AuditEventType.EXECUTION_FAILED,
            request,
            {"failure_reason": "analysis directory not found"},
        )
        transition_to(
            db,
            request,
            ExecutionRequestStatus.FAILED,
            f"analysis directory not found: {analysis_dir}",
        )
        return

    entrypoint = bundle.entrypoint
    if not entrypoint:
        request.log = f"[{ts}] EXECUTION FAILED: no entrypoint configured"
        db.commit()
        _emit_execution_event(
            db,
            AuditEventType.EXECUTION_FAILED,
            request,
            {"failure_reason": "no entrypoint configured"},
        )
        transition_to(
            db, request, ExecutionRequestStatus.FAILED, "no entrypoint configured"
        )
        return

    interpreter_str = bundle.interpreter or "python"
    try:
        interpreter = Interpreter(interpreter_str)
    except ValueError:
        request.log = (
            f"[{_timestamp()}] EXECUTION FAILED: "
            f"unknown interpreter '{interpreter_str}'"
        )
        db.commit()
        _emit_execution_event(
            db,
            AuditEventType.EXECUTION_FAILED,
            request,
            {"failure_reason": f"unknown interpreter '{interpreter_str}'"},
        )
        transition_to(
            db,
            request,
            ExecutionRequestStatus.FAILED,
            f"unknown interpreter '{interpreter_str}'",
        )
        return
    command = build_command(
        interpreter=interpreter,
        entrypoint=entrypoint,
        arguments=bundle.arguments,
        params_file=bundle_params_file(analysis_dir),
    )
    output_dir = OUTPUT_ROOT / str(request.id)
    data_mounts = resolve_mounts(bundle, db)
    timeout = request.timeout_seconds

    profile = profile_for(env.runtime)
    image_record = bundle.execution_image
    emulated_platforms = list(getattr(image_record, "emulated_platforms", []) or [])
    emulation_platform = None
    if profile.workflow and emulated_platforms:
        if not settings.execution_emulation_enabled:
            request.log = (
                f"[{_timestamp()}] EXECUTION FAILED: this bundle was built with "
                f"emulated image platform(s) {', '.join(emulated_platforms)}, but "
                "execution emulation is disabled on this host."
            )
            db.commit()
            _emit_execution_event(
                db,
                AuditEventType.EXECUTION_FAILED,
                request,
                {"failure_reason": "emulation disabled for emulated image"},
            )
            transition_to(
                db,
                request,
                ExecutionRequestStatus.FAILED,
                "emulation disabled for emulated image",
            )
            return
        emulation_platform = emulated_platforms[0]

    exec_start = _timestamp()
    preamble = (
        f"[{exec_start}] EXECUTION STARTED\n"
        f"[exec] bundle={bundle.name} interpreter={interpreter_str} "
        f"entrypoint={entrypoint}\n"
        f"[exec] command={' '.join(command)}\n"
        f"[exec] image={image}\n"
        f"[exec] platforms={getattr(image_record, 'platforms', {}) or {}}\n"
        f"[exec] image_digest={getattr(image_record, 'image_digest', '') or 'not recorded'}\n"
        f"[exec] emulation={emulation_platform or 'none'}\n"
        f"[exec] timeout={timeout}s"
    )
    request.log = preamble
    db.commit()

    _emit_execution_event(
        db,
        AuditEventType.EXECUTION_STARTED,
        request,
        {
            "platforms": getattr(image_record, "platforms", {}) or {},
            "emulation_platform": emulation_platform,
        },
    )
    transition_to(db, request, ExecutionRequestStatus.RUNNING)

    mount_remap = {}
    if settings.host_data_root:
        mount_remap[settings.data_root] = settings.host_data_root
    if settings.host_resource_manifest_dir:
        mount_remap[settings.resource_manifest_dir] = (
            settings.host_resource_manifest_dir
        )
    executor = DockerExecutor(mount_remap=mount_remap)

    scratch_path = None
    scratch_gid = None
    if settings.execution_scratch_enabled:
        try:
            allocation = ScratchClient().allocate(
                str(request.id),
                request.disk_limit_mb or settings.execution_disk_limit_mb,
                # The workflow class runs root inside a Sysbox user namespace;
                # the job's gid is not mapped there, so its scratch cannot be
                # group-isolated. Its boundary is the user namespace.
                shared=profile.workflow,
            )
            if not allocation.layout:
                raise ScratchError(
                    "the host scratch provisioner did not report a directory "
                    "layout; restart it with scripts/setup-storage.sh"
                )
            scratch_path = allocation.path
            scratch_gid = None if profile.workflow else allocation.gid
        except ScratchError as e:
            exec_end = _timestamp()
            request.log = f"{preamble}\n[{exec_end}] EXECUTION FAILED: {e}"
            db.commit()
            _emit_execution_event(
                db, AuditEventType.EXECUTION_FAILED, request, {"failure_reason": str(e)}
            )
            transition_to(db, request, ExecutionRequestStatus.FAILED, str(e))
            return

    def cancel_check() -> bool:
        try:
            current = (
                db.query(ExecutionRequest.status)
                .filter(ExecutionRequest.id == request.id)
                .scalar()
            )
            return current == ExecutionRequestStatus.CANCELLING
        except Exception:
            return False

    try:
        result = executor.run(
            image=image,
            analysis_dir=analysis_dir,
            command=command,
            mounts=data_mounts,
            output_dir=output_dir,
            timeout=timeout,
            env=container_env(interpreter),
            network_enabled=False,
            runtime=profile.runtime,
            user=profile.user,
            pids_limit=profile.pids_limit,
            cancel_check=cancel_check,
            scratch_dir=scratch_path,
            group_id=scratch_gid,
            workflow=profile.workflow,
            emulation_platform=emulation_platform,
        )
    except TimeoutError:
        exec_end = _timestamp()
        request.log = (
            f"{preamble}\n"
            f"[{exec_end}] EXECUTION TIMED OUT after {timeout}s\n"
            f"[exec] No output captured \u2014 container was terminated"
        )
        db.commit()
        _emit_execution_event(
            db, AuditEventType.EXECUTION_FAILED, request, {"failure_reason": "timeout"}
        )
        transition_to(db, request, ExecutionRequestStatus.FAILED, "timeout")
        return
    except CancelledError:
        exec_end = _timestamp()
        db.refresh(request)
        cancelled_by = request.cancelled_by_id or WORKER_USER_ID
        request.status = ExecutionRequestStatus.CANCELLED
        request.cancelled_at = datetime.now(timezone.utc)
        request.log = (
            f"{preamble}\n"
            f"[{exec_end}] EXECUTION CANCELLED\n"
            f"[exec] Cancelled by: {cancelled_by}\n"
            f"[exec] Reason: {request.cancellation_reason or 'Not specified'}\n"
            f"[exec] Container was terminated administratively"
        )
        create_audit_event(
            db,
            event_type=AuditEventType.EXECUTION_CANCELLED,
            actor_id=cancelled_by,
            project_id=request.project_id,
            resource_type="execution_request",
            resource_id=request.id,
            metadata={"reason": request.cancellation_reason or ""},
        )
        db.commit()
        logger.info("Request %s \u2192 cancelled (by %s)", request.id, cancelled_by)
        return
    except Exception as e:
        exec_end = _timestamp()
        request.log = f"{preamble}\n[{exec_end}] EXECUTION FAILED: {e}"
        db.commit()
        _emit_execution_event(
            db, AuditEventType.EXECUTION_FAILED, request, {"failure_reason": str(e)}
        )
        transition_to(db, request, ExecutionRequestStatus.FAILED, str(e))
        return
    finally:
        if scratch_path is not None:
            try:
                ScratchClient().release(str(request.id))
            except ScratchError as e:
                logger.warning("Scratch release failed for %s: %s", request.id, e)

    exit_code = result.exit_code
    stderr = result.stderr
    log_body = ""
    if result.stdout:
        log_body += f"[exec] stdout:\n{result.stdout.rstrip()}\n"
    if result.stderr:
        log_body += f"[exec] stderr:\n{result.stderr.rstrip()}\n"

    exec_end = _timestamp()

    if exit_code != 0:
        logger.error("Execution failed (exit %s): %s", exit_code, stderr or "")
        request.log = (
            f"{preamble}\n"
            f"[{exec_end}] EXECUTION FAILED (exit code {exit_code})\n"
            f"{log_body}"
        )
        db.commit()
        _emit_execution_event(
            db,
            AuditEventType.EXECUTION_FAILED,
            request,
            {"failure_reason": f"exit code {exit_code}"},
        )
        transition_to(
            db,
            request,
            ExecutionRequestStatus.FAILED,
            f"exit code {exit_code}",
        )
        return

    db.refresh(request)
    if request.status == ExecutionRequestStatus.CANCELLING:
        request.cancelled_by_id = None
        request.cancellation_reason = None
        db.commit()

    output_set = ensure_output_set(db, request.id)
    output_count = 0
    if output_dir.is_dir():
        for root, dirs, files in os.walk(output_dir):
            for fname in files:
                fpath = os.path.join(root, fname)
                relative = os.path.relpath(fpath, output_dir)
                register_set_output(db, output_set.id, relative, os.path.getsize(fpath))
                output_count += 1
                logger.info(
                    "Registered output: %s (%s bytes)", relative, os.path.getsize(fpath)
                )

    request.log = (
        f"{preamble}\n"
        f"[{exec_end}] EXECUTION COMPLETED (exit code 0)\n"
        f"{log_body}"
        f"[exec] Output files: {output_count}"
    )
    create_audit_event(
        db,
        event_type=AuditEventType.OUTPUT_SET_CREATED,
        actor_id=WORKER_USER_ID,
        project_id=request.project_id,
        resource_type="output_set",
        resource_id=output_set.id,
        metadata={"file_count": output_count},
    )
    evaluate_output_set(
        db,
        output_set,
        root=output_dir,
        stage="registration",
        actor_id=WORKER_USER_ID,
    )
    db.commit()
    _emit_execution_event(
        db, AuditEventType.EXECUTION_COMPLETED, request, {"output_count": output_count}
    )
    transition_to(db, request, ExecutionRequestStatus.COMPLETED)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


def main():
    global _disk_low_logged, _last_digest_refresh, _build_paused_logged

    logger.info("Worker starting")
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    backoff = 1
    recovered = False

    while not _shutdown_requested:
        try:
            db = SessionLocal()
            backoff = 1
        except Exception as e:
            logger.warning("Database connection failed (retry in %ds): %s", backoff, e)
            time.sleep(backoff)
            backoff = min(backoff * 2, BACKOFF_MAX)
            continue

        try:
            if not recovered:
                # The first successful connection is the moment this process can
                # see the work its predecessor left behind.
                recover_interrupted_work(db)
                reconcile_scratch(db)
                refresh_runtime_digests(db)
                recovered = True

            if time.monotonic() - _last_digest_refresh >= DIGEST_REFRESH_SECONDS:
                refresh_runtime_digests(db)
                _last_digest_refresh = time.monotonic()

            sweep_stale_work(db)

            # Admission control: never start new work when the execution store
            # has less free space than the configured floor. Queued work stays
            # PENDING and resumes when headroom returns.
            storage = disk_status()
            if storage.ok and settings.execution_scratch_enabled:
                scratch_gb = (settings.execution_disk_limit_mb + 1023) // 1024
                storage = disk_status(
                    settings.scratch_dir,
                    minimum_gb=settings.min_free_disk_gb + scratch_gb,
                )
            if not storage.ok:
                if not _disk_low_logged:
                    logger.warning(
                        "Worker paused: %.1f GiB free on %s, below minimum %s GiB",
                        storage.free_gb,
                        storage.path,
                        storage.minimum_gb,
                    )
                    _disk_low_logged = True
                time.sleep(POLL_INTERVAL)
                continue
            if _disk_low_logged:
                logger.info(
                    "Disk headroom restored: %.1f GiB free on %s",
                    storage.free_gb,
                    storage.path,
                )
                _disk_low_logged = False

            # A build's transient storage is several times its finished image
            # and is bounded only by detection while it runs, so it starts only
            # with headroom beyond the admission floor. Queued builds wait.
            build_room = disk_status(
                minimum_gb=settings.min_free_disk_gb + settings.build_headroom_gb
            )
            if not build_room.ok:
                if not _build_paused_logged:
                    logger.warning(
                        "Builds paused: %.1f GiB free; a build needs %s GiB "
                        "before it starts",
                        build_room.free_gb,
                        settings.min_free_disk_gb + settings.build_headroom_gb,
                    )
                    _build_paused_logged = True
            elif _build_paused_logged:
                logger.info(
                    "Build headroom restored: %.1f GiB free", build_room.free_gb
                )
                _build_paused_logged = False
            pending_builds = get_pending_builds(db) if build_room.ok else []
            for build in pending_builds:
                if _shutdown_requested:
                    break
                logger.info("Processing build %s", build.id)
                process_build(db, build)

            if _shutdown_requested:
                continue

            for bundle in get_bundles_ready_for_execution(db):
                if _shutdown_requested:
                    break
                logger.info(
                    "Auto-executing ready bundle %s: %s", bundle.id, bundle.name
                )
                try:
                    _auto_create_execution_request(db, bundle)
                except ValueError as e:
                    logger.warning(
                        "Auto-execution: bundle %s not eligible: %s", bundle.id, e
                    )

            if _shutdown_requested:
                continue

            pending = get_pending_requests(db)
            for request in pending:
                if _shutdown_requested:
                    break
                logger.info("Processing request %s: %s", request.id, request.name)
                execute_request(db, request)
        except Exception:
            logger.exception("Worker error")
        finally:
            db.close()

        if not _shutdown_requested:
            time.sleep(POLL_INTERVAL)

    logger.info("Worker shutdown complete")


if __name__ == "__main__":
    main()
