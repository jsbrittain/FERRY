"""Integration tests for worker execution orchestration.

Tests execute_request and resolve_mounts against a real database
with Docker SDK mocked only.  Exercises state transitions, audit
events, mount resolution, and cancellation.
"""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from worker.main import execute_request, resolve_mounts

from app.execution.base import CancelledError
from app.models.analysis_bundle import (
    AnalysisBundle,
    AnalysisBundleBuildStatus,
    AnalysisBundleStatus,
)
from app.models.audit_event import WORKER_USER_ID, AuditEvent, AuditEventType
from app.models.execution_request import ExecutionRequest, ExecutionRequestStatus
from app.models.output_set import OutputSet
from app.models.project_data_resource import ProjectResourceAllocation

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_bundle(
    db_session,
    project,
    execution_environment,
    execution_image,
    resource,
    *,
    entrypoint="run.py",
    interpreter="python",
    source_path="",
    arguments="",
    status=AnalysisBundleStatus.APPROVED_FOR_EXECUTION,
    build_status=AnalysisBundleBuildStatus.ENVIRONMENT_READY,
):
    b = AnalysisBundle(
        project_id=project.id,
        created_by_id=project.owner_id,
        execution_environment_id=execution_environment.id,
        execution_image_id=execution_image.id,
        name="Test Analysis",
        version="1.0.0",
        entrypoint=entrypoint,
        interpreter=interpreter,
        source_path=source_path,
        arguments=arguments,
        status=status,
        build_status=build_status,
    )
    allocation = (
        db_session.query(ProjectResourceAllocation)
        .filter_by(project_id=project.id, data_resource_id=resource.id)
        .first()
    )
    if allocation is None:
        db_session.add(
            ProjectResourceAllocation(
                project_id=project.id,
                data_resource_id=resource.id,
                created_by_id=project.owner_id,
            )
        )
        db_session.commit()

    b.data_resources = [resource]
    db_session.add(b)
    db_session.commit()
    db_session.refresh(b)
    return b


def _make_execution_request(db_session, project, bundle, user):
    er = ExecutionRequest(
        project_id=project.id,
        analysis_bundle_id=bundle.id,
        name="Test Execution",
        timeout_seconds=3600,
        requested_by_id=user.id,
        status=ExecutionRequestStatus.PENDING,
    )
    db_session.add(er)
    db_session.commit()
    db_session.refresh(er)
    return er


# ---------------------------------------------------------------------------
# Successful execution
# ---------------------------------------------------------------------------


@patch("worker.main.DockerExecutor")
def test_execute_request_successful(
    mock_docker_cls,
    db_session,
    project,
    execution_environment,
    execution_image,
    resource,
    worker_test_user,
    analysis_dir,
    monkeypatch,
):
    """A valid PENDING request transitions to COMPLETED with audit events."""
    monkeypatch.setattr("worker.main.ANALYSIS_ROOT", analysis_dir.parent)

    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        execution_image,
        resource,
        source_path=analysis_dir.name,
    )
    request = _make_execution_request(db_session, project, bundle, worker_test_user)

    mock_instance = MagicMock()
    mock_instance.run.return_value = MagicMock(exit_code=0, stdout="", stderr="")
    mock_docker_cls.return_value = mock_instance

    execute_request(db_session, request)
    db_session.refresh(request)

    assert request.status == ExecutionRequestStatus.COMPLETED

    events = (
        db_session.query(AuditEvent)
        .filter(AuditEvent.resource_id == request.id)
        .order_by(AuditEvent.occurred_at)
        .all()
    )
    event_types = [e.event_type for e in events]
    assert AuditEventType.EXECUTION_STARTED in event_types
    assert AuditEventType.EXECUTION_COMPLETED in event_types

    output_set = (
        db_session.query(OutputSet)
        .filter(OutputSet.execution_request_id == request.id)
        .first()
    )
    assert output_set is not None

    _call_kwargs = mock_instance.run.call_args.kwargs
    assert _call_kwargs.get("network_enabled") is False


# ---------------------------------------------------------------------------
# Cancellation
# ---------------------------------------------------------------------------


@patch("worker.main.DockerExecutor")
def test_execute_request_passes_emulated_platform_to_workflow(
    mock_docker_cls,
    db_session,
    project,
    execution_environment,
    execution_image,
    resource,
    worker_test_user,
    analysis_dir,
    monkeypatch,
):
    """A workflow image with a foreign-architecture task enables the helper."""
    monkeypatch.setattr("worker.main.ANALYSIS_ROOT", analysis_dir.parent)
    monkeypatch.setattr("worker.main.settings.execution_emulation_enabled", True)
    execution_environment.runtime = "nextflow-25.10"
    execution_image.platforms = {"repo/tool:1": "linux/amd64"}
    execution_image.emulated_platforms = ["linux/amd64"]
    db_session.commit()

    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        execution_image,
        resource,
        source_path=analysis_dir.name,
    )
    request = _make_execution_request(db_session, project, bundle, worker_test_user)

    mock_instance = MagicMock()
    mock_instance.run.return_value = MagicMock(exit_code=0, stdout="", stderr="")
    mock_docker_cls.return_value = mock_instance

    execute_request(db_session, request)
    db_session.refresh(request)

    assert request.status == ExecutionRequestStatus.COMPLETED
    kwargs = mock_instance.run.call_args.kwargs
    assert kwargs["workflow"] is True
    assert kwargs["emulation_platform"] == "linux/amd64"
    started = (
        db_session.query(AuditEvent)
        .filter(
            AuditEvent.resource_id == request.id,
            AuditEvent.event_type == AuditEventType.EXECUTION_STARTED,
        )
        .one()
    )
    assert started.event_metadata["emulation_platform"] == "linux/amd64"


@patch("worker.main.DockerExecutor")
def test_execute_request_rejects_emulated_image_when_host_opts_out(
    mock_docker_cls,
    db_session,
    project,
    execution_environment,
    execution_image,
    resource,
    worker_test_user,
    analysis_dir,
    monkeypatch,
):
    monkeypatch.setattr("worker.main.ANALYSIS_ROOT", analysis_dir.parent)
    monkeypatch.setattr("worker.main.settings.execution_emulation_enabled", False)
    execution_environment.runtime = "nextflow-25.10"
    execution_image.emulated_platforms = ["linux/amd64"]
    db_session.commit()

    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        execution_image,
        resource,
        source_path=analysis_dir.name,
    )
    request = _make_execution_request(db_session, project, bundle, worker_test_user)

    execute_request(db_session, request)
    db_session.refresh(request)

    assert request.status == ExecutionRequestStatus.FAILED
    assert "emulation is disabled" in request.log
    mock_docker_cls.assert_not_called()


@patch("worker.main.DockerExecutor")
def test_execute_request_cancelled(
    mock_docker_cls,
    db_session,
    project,
    execution_environment,
    execution_image,
    resource,
    worker_test_user,
    analysis_dir,
    monkeypatch,
):
    """A running execution that receives cancellation transitions to CANCELLED."""
    monkeypatch.setattr("worker.main.ANALYSIS_ROOT", analysis_dir.parent)

    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        execution_image,
        resource,
        source_path=analysis_dir.name,
    )
    request = _make_execution_request(db_session, project, bundle, worker_test_user)

    request.cancelled_by_id = worker_test_user.id
    request.cancellation_reason = "Operator requested stop"
    db_session.commit()

    mock_instance = MagicMock()
    mock_instance.run.side_effect = CancelledError()
    mock_docker_cls.return_value = mock_instance

    execute_request(db_session, request)
    db_session.refresh(request)

    assert request.status == ExecutionRequestStatus.CANCELLED
    assert request.cancelled_at is not None
    assert request.cancellation_reason == "Operator requested stop"

    cancelled_event = (
        db_session.query(AuditEvent)
        .filter(
            AuditEvent.resource_id == request.id,
            AuditEvent.event_type == AuditEventType.EXECUTION_CANCELLED,
        )
        .first()
    )
    assert cancelled_event is not None
    assert cancelled_event.actor_id == worker_test_user.id


# ---------------------------------------------------------------------------
# Pre-flight validation failures
# ---------------------------------------------------------------------------


def _scenario_no_env(bundle):
    bundle.execution_environment_id = None
    return bundle


def _scenario_no_entrypoint(bundle):
    bundle.entrypoint = ""
    return bundle


def _scenario_bad_interpreter(bundle):
    bundle.interpreter = "nonexistent"
    return bundle


@pytest.mark.parametrize(
    "scenario,setup_fn,expected_fragment",
    [
        ("no-environment", _scenario_no_env, "no execution environment configured"),
        ("no-entrypoint", _scenario_no_entrypoint, "no entrypoint configured"),
        ("bad-interpreter", _scenario_bad_interpreter, "unknown interpreter"),
    ],
    ids=[
        "no-environment-configured",
        "no-entrypoint",
        "unknown-interpreter",
    ],
)
@patch("worker.main.DockerExecutor")
def test_execute_request_validation_failure(
    mock_docker_cls,
    scenario,
    setup_fn,
    expected_fragment,
    db_session,
    project,
    execution_environment,
    execution_image,
    resource,
    worker_test_user,
    analysis_dir,
    monkeypatch,
):
    """Validation checks on bundle fields correctly transition to FAILED."""
    monkeypatch.setattr("worker.main.ANALYSIS_ROOT", analysis_dir.parent)
    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        execution_image,
        resource,
        source_path=analysis_dir.name,
    )
    setup_fn(bundle)
    db_session.commit()
    db_session.refresh(bundle)

    request = _make_execution_request(db_session, project, bundle, worker_test_user)

    execute_request(db_session, request)
    db_session.refresh(request)

    assert request.status == ExecutionRequestStatus.FAILED
    failed_event = (
        db_session.query(AuditEvent)
        .filter(
            AuditEvent.resource_id == request.id,
            AuditEvent.event_type == AuditEventType.EXECUTION_FAILED,
        )
        .first()
    )
    assert failed_event is not None
    assert failed_event.actor_id == WORKER_USER_ID
    assert expected_fragment in (request.log or "")
    mock_docker_cls.assert_not_called()


# ---------------------------------------------------------------------------
# Mount resolution
# ---------------------------------------------------------------------------


def test_resolve_mounts_valid(
    db_session,
    project,
    execution_environment,
    execution_image,
    resource,
):
    """Valid resources produce correctly structured mounts."""
    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        execution_image,
        resource,
    )
    mounts = resolve_mounts(bundle, db_session)
    assert len(mounts) > 0
    for _source, target, read_only in mounts:
        assert target.startswith("/data/")
        assert read_only is True


@patch("worker.main.DockerExecutor")
def test_execute_request_allocates_and_releases_scratch(
    mock_docker_cls,
    db_session,
    project,
    execution_environment,
    execution_image,
    resource,
    worker_test_user,
    analysis_dir,
    monkeypatch,
):
    monkeypatch.setattr("worker.main.ANALYSIS_ROOT", analysis_dir.parent)
    monkeypatch.setattr("worker.main.settings.execution_scratch_enabled", True)

    class FakeScratch:
        def __init__(self):
            self.allocated = []
            self.released = []

        def allocate(self, request_id, size_mb, *, shared=False):
            from types import SimpleNamespace

            self.allocated.append((request_id, size_mb, shared))
            path = analysis_dir.parent / "scratch" / request_id
            return SimpleNamespace(
                path=path,
                gid=1234,
                layout={
                    "work": str(path / "work"),
                    "output": str(path / "output"),
                },
            )

        def release(self, request_id):
            self.released.append(request_id)

    fake = FakeScratch()
    monkeypatch.setattr("worker.main.ScratchClient", lambda: fake)

    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        execution_image,
        resource,
        source_path=analysis_dir.name,
    )
    request = _make_execution_request(db_session, project, bundle, worker_test_user)

    mock_instance = MagicMock()
    mock_instance.run.return_value = MagicMock(exit_code=0, stdout="", stderr="")
    mock_docker_cls.return_value = mock_instance

    execute_request(db_session, request)

    assert fake.allocated and fake.allocated[0][0] == str(request.id)
    assert fake.released == [str(request.id)]
    kwargs = mock_instance.run.call_args.kwargs
    assert kwargs["scratch_dir"] == analysis_dir.parent / "scratch" / str(request.id)
    assert kwargs["workflow"] is False


def test_reconcile_scratch_releases_terminal_allocations(
    db_session,
    project,
    execution_environment,
    execution_image,
    resource,
    worker_test_user,
    monkeypatch,
):
    from worker.main import reconcile_scratch

    monkeypatch.setattr("worker.main.settings.execution_scratch_enabled", True)
    pending = _make_execution_request(
        db_session,
        project,
        _make_bundle(
            db_session, project, execution_environment, execution_image, resource
        ),
        worker_test_user,
    )
    terminal = _make_execution_request(
        db_session,
        project,
        _make_bundle(
            db_session, project, execution_environment, execution_image, resource
        ),
        worker_test_user,
    )
    terminal.status = ExecutionRequestStatus.COMPLETED
    db_session.commit()

    class FakeScratch:
        def __init__(self):
            self.released = []

        def list_allocations(self):
            return [{"id": str(pending.id)}, {"id": str(terminal.id)}]

        def release(self, request_id):
            self.released.append(request_id)

    fake = FakeScratch()
    monkeypatch.setattr("worker.main.ScratchClient", lambda: fake)

    reconcile_scratch(db_session)

    assert fake.released == [str(terminal.id)]


def test_build_image_size_limit():
    from worker.main import _image_size_error

    assert _image_size_error(0, 1) is None
    assert _image_size_error(1024 * 1024, 1) is None
    error = _image_size_error(2 * 1024 * 1024, 1)
    assert error is not None
    assert "above the platform limit" in error


def test_resolve_analysis_dir_rejects_escape(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from worker.main import resolve_analysis_dir

    monkeypatch.setattr("worker.main.ANALYSIS_ROOT", tmp_path)
    bundle = SimpleNamespace(id="bundle-id", source_path="../../etc")
    try:
        resolve_analysis_dir(bundle)
    except ValueError as exc:
        assert "escapes the bundle store" in str(exc)
    else:
        raise AssertionError("path escape was not rejected")


@patch("worker.main.docker.from_env")
@patch("worker.main.DockerExecutor")
def test_execute_request_rejects_image_digest_mismatch(
    mock_docker_cls,
    mock_from_env,
    db_session,
    project,
    execution_environment,
    execution_image,
    resource,
    worker_test_user,
    analysis_dir,
    monkeypatch,
):
    """An image whose content no longer matches the approved digest must not run."""
    monkeypatch.setattr("worker.main.ANALYSIS_ROOT", analysis_dir.parent)
    execution_image.image_digest = "sha256:approved"
    db_session.commit()

    fake_client = MagicMock()
    fake_client.images.get.return_value.id = "sha256:other"
    mock_from_env.return_value = fake_client

    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        execution_image,
        resource,
        source_path=analysis_dir.name,
    )
    request = _make_execution_request(db_session, project, bundle, worker_test_user)

    execute_request(db_session, request)
    db_session.refresh(request)

    assert request.status == ExecutionRequestStatus.FAILED
    assert "image digest mismatch" in (request.log or "")
    mock_docker_cls.assert_not_called()

    event = (
        db_session.query(AuditEvent)
        .filter(
            AuditEvent.resource_id == request.id,
            AuditEvent.event_type == AuditEventType.EXECUTION_FAILED,
        )
        .first()
    )
    assert event is not None
    assert event.event_metadata["failure_reason"] == "image_digest_mismatch"


@patch("worker.main.DockerExecutor")
def test_execute_request_rejects_revoked_data_access(
    mock_docker_cls,
    db_session,
    project,
    execution_environment,
    execution_image,
    resource,
    worker_test_user,
    analysis_dir,
    monkeypatch,
):
    """A resource deallocated after approval must not be mounted."""
    monkeypatch.setattr("worker.main.ANALYSIS_ROOT", analysis_dir.parent)
    bundle = _make_bundle(
        db_session,
        project,
        execution_environment,
        execution_image,
        resource,
        source_path=analysis_dir.name,
    )
    allocation = (
        db_session.query(ProjectResourceAllocation)
        .filter_by(project_id=project.id, data_resource_id=resource.id)
        .first()
    )
    allocation.revoked_at = datetime.now(timezone.utc)
    db_session.commit()

    request = _make_execution_request(db_session, project, bundle, worker_test_user)
    execute_request(db_session, request)
    db_session.refresh(request)

    assert request.status == ExecutionRequestStatus.FAILED
    assert "not allocated" in (request.log or "")
    mock_docker_cls.assert_not_called()

    event = (
        db_session.query(AuditEvent)
        .filter(
            AuditEvent.resource_id == request.id,
            AuditEvent.event_type == AuditEventType.EXECUTION_FAILED,
        )
        .first()
    )
    assert event is not None
    assert event.event_metadata["failure_reason"] == "data_access_revoked"
