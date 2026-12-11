import json
import zipfile

import pytest

from app.models.analysis_bundle import AnalysisBundle
from app.models.audit_event import WORKER_USER_ID, AuditEvent, AuditEventType
from app.models.execution_environment import ExecutionEnvironment
from app.models.execution_request import ExecutionRequest, ExecutionRequestStatus
from app.models.output import Output
from app.models.output_set import OutputSet, OutputSetStatus
from app.models.project import Project
from app.models.project_membership import ProjectMembership
from app.services import output_service, output_set_service
from app.services.output_policy_service import POLICY_VERSION, evaluate_output_set
from tests.fixtures.dlp import ADVISORY_OUTPUT, blocked_payload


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
        # The clean path declares summary.csv; other tests produce undeclared
        # files and expect the advisory unexpected-files finding.
        outputs=["summary.csv"],
        outputs_declared=True,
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
    assert body["policy_report"]["status"] == "pass"

    db_session.refresh(pending_output_set)
    assert pending_output_set.status is OutputSetStatus.RELEASED
    assert pending_output_set.approved_at is not None
    assert pending_output_set.released_at is not None
    assert pending_output_set.release_package_path is not None
    assert (tmp_path / "releases" / f"{pending_output_set.id}.zip").is_file()

    with zipfile.ZipFile(
        tmp_path / "releases" / f"{pending_output_set.id}.zip"
    ) as archive:
        metadata = json.loads(archive.read("execution_metadata.json"))
    assert metadata["policy_version"] == POLICY_VERSION
    assert metadata["policy_report"]["status"] == "pass"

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


def _prepare_output_dir(tmp_path, output_set):
    output_dir = tmp_path / "outputs" / str(output_set.execution_request_id)
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def test_policy_blocks_executable_output(
    client, db_session, pending_output_set, tmp_path, monkeypatch
):
    monkeypatch.setattr(output_set_service, "RELEASE_ROOT", tmp_path / "releases")
    monkeypatch.setattr(output_set_service, "OUTPUT_ROOT", tmp_path / "outputs")
    monkeypatch.setattr(output_service, "OUTPUT_ROOT", tmp_path / "outputs")

    output_dir = _prepare_output_dir(tmp_path, pending_output_set)
    (output_dir / "payload.bin").write_bytes(blocked_payload())

    response = client.post(f"/api/admin/output-sets/{pending_output_set.id}/approve")

    assert response.status_code == 422
    assert "Release blocked by policy" in response.json()["detail"]

    db_session.refresh(pending_output_set)
    assert pending_output_set.status is OutputSetStatus.PENDING_REVIEW
    assert pending_output_set.policy_report["status"] == "block"
    assert not (tmp_path / "releases" / f"{pending_output_set.id}.zip").exists()

    events = (
        db_session.query(AuditEvent)
        .filter(
            AuditEvent.resource_id == pending_output_set.id,
            AuditEvent.event_type == AuditEventType.OUTPUT_SET_POLICY_FLAGGED,
        )
        .all()
    )
    assert events
    event = events[0]
    assert event.event_metadata["stage"] == "release"
    assert event.event_metadata["status"] == "block"
    assert "executable_content" in event.event_metadata["rules"]
    assert event.event_metadata["version"] == POLICY_VERSION


def test_policy_flag_is_recorded_and_release_proceeds(
    client, db_session, pending_output_set, tmp_path, monkeypatch
):
    monkeypatch.setattr(output_set_service, "RELEASE_ROOT", tmp_path / "releases")
    monkeypatch.setattr(output_set_service, "OUTPUT_ROOT", tmp_path / "outputs")
    monkeypatch.setattr(output_service, "OUTPUT_ROOT", tmp_path / "outputs")

    output_dir = _prepare_output_dir(tmp_path, pending_output_set)
    (output_dir / "records.csv").write_bytes(ADVISORY_OUTPUT)

    response = client.post(f"/api/admin/output-sets/{pending_output_set.id}/approve")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "released"
    assert body["policy_report"]["status"] == "flag"
    assert any(
        finding["rule"] == "possible_email"
        for finding in body["policy_report"]["findings"]
    )

    events = (
        db_session.query(AuditEvent)
        .filter(AuditEvent.resource_id == pending_output_set.id)
        .all()
    )
    event_types = {event.event_type for event in events}
    assert AuditEventType.OUTPUT_SET_POLICY_FLAGGED in event_types
    assert AuditEventType.OUTPUT_SET_APPROVED in event_types

    policy_event = next(
        event
        for event in events
        if event.event_type == AuditEventType.OUTPUT_SET_POLICY_FLAGGED
    )
    assert policy_event.event_metadata["stage"] == "release"
    assert policy_event.event_metadata["status"] == "flag"
    assert "possible_email" in policy_event.event_metadata["rules"]

    with zipfile.ZipFile(
        tmp_path / "releases" / f"{pending_output_set.id}.zip"
    ) as archive:
        metadata = json.loads(archive.read("execution_metadata.json"))
    assert metadata["policy_report"]["status"] == "flag"


def test_release_rechecks_a_file_changed_after_registration(
    client, db_session, pending_output_set, tmp_path, monkeypatch
):
    monkeypatch.setattr(output_set_service, "RELEASE_ROOT", tmp_path / "releases")
    monkeypatch.setattr(output_set_service, "OUTPUT_ROOT", tmp_path / "outputs")
    monkeypatch.setattr(output_service, "OUTPUT_ROOT", tmp_path / "outputs")

    output_dir = _prepare_output_dir(tmp_path, pending_output_set)
    clean = output_dir / "summary.csv"
    clean.write_text("a,b\n1,2\n")

    report = evaluate_output_set(
        db_session,
        pending_output_set,
        root=output_dir,
        stage="registration",
        actor_id=WORKER_USER_ID,
    )
    db_session.commit()
    assert report["status"] == "pass"

    # The file changes between registration and release; the release check must
    # see the current bytes, not the registration report.
    clean.write_bytes(blocked_payload())

    response = client.post(f"/api/admin/output-sets/{pending_output_set.id}/approve")

    assert response.status_code == 422
    db_session.refresh(pending_output_set)
    assert pending_output_set.status is OutputSetStatus.PENDING_REVIEW
    assert pending_output_set.policy_report["status"] == "block"
    assert not (tmp_path / "releases" / f"{pending_output_set.id}.zip").exists()


def test_missing_declaration_is_flagged_at_registration(
    db_session, pending_output_set, tmp_path, monkeypatch
):
    monkeypatch.setattr(output_set_service, "RELEASE_ROOT", tmp_path / "releases")
    monkeypatch.setattr(output_set_service, "OUTPUT_ROOT", tmp_path / "outputs")
    monkeypatch.setattr(output_service, "OUTPUT_ROOT", tmp_path / "outputs")

    bundle = pending_output_set.execution_request.analysis_bundle
    bundle.outputs = []
    bundle.outputs_declared = False
    db_session.commit()

    output_dir = _prepare_output_dir(tmp_path, pending_output_set)
    (output_dir / "summary.csv").write_text("a,b\n1,2\n")

    report = evaluate_output_set(
        db_session,
        pending_output_set,
        root=output_dir,
        stage="registration",
        actor_id=WORKER_USER_ID,
    )
    db_session.commit()

    assert report["status"] == "flag"
    assert "missing_outputs_declaration" in {
        finding["rule"] for finding in report["findings"]
    }


def test_registration_evaluation_persists_report_and_audits_flag(
    db_session, pending_output_set, tmp_path, monkeypatch
):
    monkeypatch.setattr(output_set_service, "RELEASE_ROOT", tmp_path / "releases")
    monkeypatch.setattr(output_set_service, "OUTPUT_ROOT", tmp_path / "outputs")
    monkeypatch.setattr(output_service, "OUTPUT_ROOT", tmp_path / "outputs")

    output_dir = _prepare_output_dir(tmp_path, pending_output_set)
    (output_dir / "records.csv").write_bytes(ADVISORY_OUTPUT)

    report = evaluate_output_set(
        db_session,
        pending_output_set,
        root=output_dir,
        stage="registration",
        actor_id=WORKER_USER_ID,
    )
    db_session.commit()

    assert report["status"] == "flag"
    db_session.refresh(pending_output_set)
    assert pending_output_set.policy_version == POLICY_VERSION
    assert pending_output_set.policy_report["status"] == "flag"

    event = (
        db_session.query(AuditEvent)
        .filter(
            AuditEvent.resource_id == pending_output_set.id,
            AuditEvent.event_type == AuditEventType.OUTPUT_SET_POLICY_FLAGGED,
        )
        .first()
    )
    assert event is not None
    assert event.event_metadata["stage"] == "registration"
    assert "possible_email" in event.event_metadata["rules"]


def test_recheck_refreshes_a_stale_pass_report(
    client, db_session, pending_output_set, tmp_path, monkeypatch
):
    monkeypatch.setattr(output_set_service, "RELEASE_ROOT", tmp_path / "releases")
    monkeypatch.setattr(output_set_service, "OUTPUT_ROOT", tmp_path / "outputs")
    monkeypatch.setattr(output_service, "OUTPUT_ROOT", tmp_path / "outputs")

    # Simulate a report written by an older worker: it says pass even though the
    # bundle has no outputs.yml and the set has a produced file.
    bundle = pending_output_set.execution_request.analysis_bundle
    bundle.outputs = []
    bundle.outputs_declared = False
    pending_output_set.policy_report = {
        "version": POLICY_VERSION,
        "status": "pass",
        "findings": [],
        "checked_files": 0,
        "total_bytes": 0,
    }
    pending_output_set.policy_version = POLICY_VERSION
    db_session.commit()

    output_dir = _prepare_output_dir(tmp_path, pending_output_set)
    (output_dir / "summary.csv").write_text("a,b\n1,2\n")

    response = client.post(f"/api/admin/output-sets/{pending_output_set.id}/recheck")

    assert response.status_code == 200
    body = response.json()
    assert body["policy_report"]["status"] == "flag"
    rules = {finding["rule"] for finding in body["policy_report"]["findings"]}
    assert "missing_outputs_declaration" in rules
    assert any(
        "outputs.yml" in finding["message"]
        for finding in body["policy_report"]["findings"]
    )
    assert body["policy_version"] == POLICY_VERSION

    db_session.refresh(pending_output_set)
    assert pending_output_set.policy_report["status"] == "flag"

    events = (
        db_session.query(AuditEvent)
        .filter(
            AuditEvent.resource_id == pending_output_set.id,
            AuditEvent.event_type == AuditEventType.OUTPUT_SET_POLICY_FLAGGED,
        )
        .all()
    )
    assert any(event.event_metadata["stage"] == "review" for event in events)
