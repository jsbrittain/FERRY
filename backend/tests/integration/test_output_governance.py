import pytest

from app.models.analysis_bundle import AnalysisBundle
from app.models.audit_event import AuditEvent, AuditEventType
from app.models.execution_environment import ExecutionEnvironment
from app.models.execution_request import ExecutionRequest, ExecutionRequestStatus
from app.models.output import Output
from app.models.output_set import OutputSet, OutputSetStatus
from app.models.project import Project
from app.models.project_membership import ProjectMembership
from app.services import output_service, output_set_service


@pytest.fixture
def project(db_session, admin_user):
    project = Project(name="Output Governance", owner_id=admin_user.id)
    db_session.add(project)
    db_session.flush()
    db_session.add(
        ProjectMembership(
            project_id=project.id,
            user_id=admin_user.id,
            created_by_id=admin_user.id,
        )
    )
    db_session.commit()
    db_session.refresh(project)
    return project


@pytest.fixture
def pending_output_set(db_session, project, admin_user):
    environment = ExecutionEnvironment(
        identifier="output-governance-env",
        name="Output Governance Environment",
        runtime="python-3.13",
        description="Test environment",
        status="active",
        image_reference="ferry/python-3.13:3.13.18",
    )
    db_session.add(environment)
    db_session.flush()

    bundle = AnalysisBundle(
        project_id=project.id,
        created_by_id=admin_user.id,
        execution_environment_id=environment.id,
        name="Output Governance Bundle",
        version="1.0.0",
        entrypoint="run.py",
    )
    db_session.add(bundle)
    db_session.flush()

    execution = ExecutionRequest(
        project_id=project.id,
        analysis_bundle_id=bundle.id,
        name="Output Governance Execution",
        status=ExecutionRequestStatus.COMPLETED,
        requested_by_id=admin_user.id,
    )
    db_session.add(execution)
    db_session.flush()

    output_set = OutputSet(
        execution_request_id=execution.id,
        status=OutputSetStatus.PENDING_REVIEW,
    )
    db_session.add(output_set)
    db_session.flush()
    db_session.add(
        Output(
            output_set_id=output_set.id,
            filename="summary.csv",
            size=10,
        )
    )
    db_session.commit()
    db_session.refresh(output_set)
    return output_set


def test_approval_releases_and_records_both_audit_events(
    client, db_session, pending_output_set, tmp_path, monkeypatch
):
    monkeypatch.setattr(output_set_service, "RELEASE_ROOT", tmp_path / "releases")
    monkeypatch.setattr(output_set_service, "OUTPUT_ROOT", tmp_path / "outputs")
    monkeypatch.setattr(output_service, "OUTPUT_ROOT", tmp_path / "outputs")

    output_dir = tmp_path / "outputs" / str(pending_output_set.execution_request_id)
    output_dir.mkdir(parents=True)
    (output_dir / "summary.csv").write_text("a,b\n1,2\n")

    response = client.post(f"/api/admin/output-sets/{pending_output_set.id}/approve")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "released"
    assert body["release_package_size"] > 0

    db_session.refresh(pending_output_set)
    assert pending_output_set.status is OutputSetStatus.RELEASED
    assert pending_output_set.approved_at is not None
    assert pending_output_set.released_at is not None
    assert pending_output_set.release_package_path is not None
    assert (tmp_path / "releases" / f"{pending_output_set.id}.zip").is_file()

    events = (
        db_session.query(AuditEvent)
        .filter(
            AuditEvent.resource_type == "output_set",
            AuditEvent.resource_id == pending_output_set.id,
        )
        .all()
    )
    event_types = {event.event_type for event in events}
    assert AuditEventType.OUTPUT_SET_APPROVED in event_types
    assert AuditEventType.OUTPUT_SET_RELEASED in event_types


def test_public_release_endpoint_is_gone(client, pending_output_set):
    response = client.post(f"/api/admin/output-sets/{pending_output_set.id}/release")
    assert response.status_code in (404, 405)
