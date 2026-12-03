"""Integration tests for interrupted-work recovery.

Work that is running when the worker stops is invisible to the poll loop, which
only selects PENDING requests. These tests prove that such work is requeued or
failed explicitly, so a bundle can never sit in "building" forever.
"""

import uuid
from datetime import datetime, timedelta, timezone


from worker.main import (
    MAX_WORK_ATTEMPTS,
    recover_interrupted_work,
    sweep_stale_work,
)

from app.models.analysis_bundle import (
    AnalysisBundle,
    AnalysisBundleBuildStatus,
    AnalysisBundleStatus,
)
from app.models.audit_event import AuditEvent, AuditEventType
from app.models.build_request import BuildRequest, BuildRequestStatus
from app.models.execution_request import ExecutionRequest, ExecutionRequestStatus


def _make_bundle(
    db_session,
    project,
    execution_environment,
    *,
    status=AnalysisBundleStatus.SUBMITTED,
    build_status=AnalysisBundleBuildStatus.ENVIRONMENT_BUILDING,
):
    bundle = AnalysisBundle(
        project_id=project.id,
        created_by_id=project.owner_id,
        execution_environment_id=execution_environment.id,
        name="Interrupted Analysis",
        version="1.0.0",
        entrypoint="run.py",
        interpreter="python",
        source_path=str(uuid.uuid4()),
        status=status,
        build_status=build_status,
    )
    db_session.add(bundle)
    db_session.commit()
    db_session.refresh(bundle)
    return bundle


def _make_build(
    db_session,
    project,
    execution_environment,
    bundle,
    *,
    status=BuildRequestStatus.BUILDING,
    attempts=0,
    timeout_seconds=3600,
    updated_at=None,
):
    build = BuildRequest(
        execution_environment_id=execution_environment.id,
        analysis_bundle_id=bundle.id,
        dependency_hash="e" * 64,
        builder_type="python",
        timeout_seconds=timeout_seconds,
        status=status,
        attempts=attempts,
    )
    db_session.add(build)
    db_session.commit()
    if updated_at is not None:
        build.updated_at = updated_at
        db_session.commit()
    db_session.refresh(build)
    return build


def _make_execution(
    db_session,
    project,
    bundle,
    user,
    *,
    status=ExecutionRequestStatus.RUNNING,
    attempts=0,
    timeout_seconds=3600,
    updated_at=None,
):
    request = ExecutionRequest(
        project_id=project.id,
        analysis_bundle_id=bundle.id,
        name="Interrupted Execution",
        timeout_seconds=timeout_seconds,
        requested_by_id=user.id,
        status=status,
        attempts=attempts,
    )
    db_session.add(request)
    db_session.commit()
    if updated_at is not None:
        request.updated_at = updated_at
        db_session.commit()
    db_session.refresh(request)
    return request


def test_startup_recovery_requeues_interrupted_build(
    db_session, project, execution_environment
):
    bundle = _make_bundle(db_session, project, execution_environment)
    build = _make_build(db_session, project, execution_environment, bundle)

    recover_interrupted_work(db_session)

    db_session.refresh(build)
    db_session.refresh(bundle)
    assert build.status == BuildRequestStatus.PENDING
    assert build.attempts == 1
    assert bundle.build_status == AnalysisBundleBuildStatus.ENVIRONMENT_NOT_BUILT
    assert "INTERRUPTED" in build.log


def test_recovery_is_idempotent(db_session, project, execution_environment):
    bundle = _make_bundle(db_session, project, execution_environment)
    build = _make_build(db_session, project, execution_environment, bundle)

    recover_interrupted_work(db_session)
    recover_interrupted_work(db_session)

    db_session.refresh(build)
    assert build.status == BuildRequestStatus.PENDING
    assert build.attempts == 1


def test_second_interruption_fails_build_and_returns_to_draft(
    db_session, project, execution_environment
):
    bundle = _make_bundle(db_session, project, execution_environment)
    build = _make_build(
        db_session,
        project,
        execution_environment,
        bundle,
        attempts=MAX_WORK_ATTEMPTS - 1,
    )

    recover_interrupted_work(db_session)

    db_session.refresh(build)
    db_session.refresh(bundle)
    assert build.status == BuildRequestStatus.FAILED
    assert build.attempts == MAX_WORK_ATTEMPTS
    assert bundle.status == AnalysisBundleStatus.DRAFT
    assert bundle.build_status == AnalysisBundleBuildStatus.ENVIRONMENT_BUILD_FAILED

    returned = (
        db_session.query(AuditEvent)
        .filter(
            AuditEvent.resource_id == bundle.id,
            AuditEvent.event_type == AuditEventType.BUNDLE_RETURNED,
        )
        .all()
    )
    assert len(returned) == 1
    assert returned[0].event_metadata["reason"] == "build_failed"


def test_startup_recovery_requeues_interrupted_execution(
    db_session, project, execution_environment, worker_test_user
):
    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        status=AnalysisBundleStatus.APPROVED_FOR_EXECUTION,
        build_status=AnalysisBundleBuildStatus.ENVIRONMENT_READY,
    )
    request = _make_execution(db_session, project, bundle, worker_test_user)

    recover_interrupted_work(db_session)

    db_session.refresh(request)
    assert request.status == ExecutionRequestStatus.PENDING
    assert request.attempts == 1
    assert "INTERRUPTED" in request.log


def test_second_interruption_fails_execution(
    db_session, project, execution_environment, worker_test_user
):
    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        status=AnalysisBundleStatus.APPROVED_FOR_EXECUTION,
        build_status=AnalysisBundleBuildStatus.ENVIRONMENT_READY,
    )
    request = _make_execution(
        db_session,
        project,
        bundle,
        worker_test_user,
        attempts=MAX_WORK_ATTEMPTS - 1,
    )

    recover_interrupted_work(db_session)

    db_session.refresh(request)
    assert request.status == ExecutionRequestStatus.FAILED
    assert request.attempts == MAX_WORK_ATTEMPTS


def test_interrupted_cancellation_completes(
    db_session, project, execution_environment, worker_test_user
):
    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        status=AnalysisBundleStatus.APPROVED_FOR_EXECUTION,
        build_status=AnalysisBundleBuildStatus.ENVIRONMENT_READY,
    )
    request = _make_execution(
        db_session,
        project,
        bundle,
        worker_test_user,
        status=ExecutionRequestStatus.CANCELLING,
    )

    recover_interrupted_work(db_session)

    db_session.refresh(request)
    assert request.status == ExecutionRequestStatus.CANCELLED


def test_stale_build_is_interrupted(db_session, project, execution_environment):
    bundle = _make_bundle(db_session, project, execution_environment)
    build = _make_build(
        db_session,
        project,
        execution_environment,
        bundle,
        timeout_seconds=60,
        updated_at=datetime.now(timezone.utc) - timedelta(minutes=30),
    )

    sweep_stale_work(db_session)

    db_session.refresh(build)
    assert build.status == BuildRequestStatus.PENDING
    assert build.attempts == 1
    assert "timeout" in build.log


def test_fresh_build_is_left_alone(db_session, project, execution_environment):
    bundle = _make_bundle(db_session, project, execution_environment)
    build = _make_build(db_session, project, execution_environment, bundle)

    sweep_stale_work(db_session)

    db_session.refresh(build)
    assert build.status == BuildRequestStatus.BUILDING
    assert build.attempts == 0


def test_stale_execution_is_interrupted(
    db_session, project, execution_environment, worker_test_user
):
    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        status=AnalysisBundleStatus.APPROVED_FOR_EXECUTION,
        build_status=AnalysisBundleBuildStatus.ENVIRONMENT_READY,
    )
    request = _make_execution(
        db_session,
        project,
        bundle,
        worker_test_user,
        timeout_seconds=60,
        updated_at=datetime.now(timezone.utc) - timedelta(minutes=30),
    )

    sweep_stale_work(db_session)

    db_session.refresh(request)
    assert request.status == ExecutionRequestStatus.PENDING
    assert request.attempts == 1
