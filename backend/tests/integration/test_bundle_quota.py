import pytest

from app.models.analysis_bundle import (
    AnalysisBundle,
    AnalysisBundleBuildStatus,
    AnalysisBundleStatus,
    BundleCheckStatus,
)
from app.models.execution_environment import ExecutionEnvironment
from app.models.project import Project
from app.models.project_membership import ProjectMembership


@pytest.fixture
def project(db_session, admin_user):
    project = Project(name="Quota Project", owner_id=admin_user.id)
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
def environment(db_session):
    env = ExecutionEnvironment(
        identifier="quota-env",
        name="Quota Environment",
        runtime="python-3.13",
        description="Test environment",
        status="active",
        image_reference="ferry/python-3.13:3.13.18",
    )
    db_session.add(env)
    db_session.commit()
    db_session.refresh(env)
    return env


def test_moderator_quota_is_snapshotted_onto_execution(
    client, db_session, project, environment, admin_user
):
    response = client.post(
        f"/api/projects/{project.id}/bundles",
        json={
            "name": "Quota analysis",
            "execution_environment_id": str(environment.id),
            "version": "1.0.0",
            "entrypoint": "run.py",
            "requested_disk_mb": 4096,
        },
    )
    assert response.status_code == 201
    bundle_id = response.json()["id"]
    assert response.json()["requested_disk_mb"] == 4096

    bundle = db_session.get(AnalysisBundle, bundle_id)
    bundle.status = AnalysisBundleStatus.SUBMITTED
    bundle.build_status = AnalysisBundleBuildStatus.ENVIRONMENT_READY
    bundle.check_status = BundleCheckStatus.PASSED
    db_session.commit()

    approval = client.post(
        f"/api/admin/bundles/{bundle_id}/approve",
        json={"approved_disk_mb": 2048},
    )
    assert approval.status_code == 200
    assert approval.json()["approved_disk_mb"] == 2048

    execution = client.post(
        f"/api/projects/{project.id}/execution-requests",
        json={"analysis_bundle_id": bundle_id},
    )
    assert execution.status_code == 201
    assert execution.json()["disk_limit_mb"] == 2048


def test_requested_quota_cannot_exceed_platform_maximum(client, project, environment):
    response = client.post(
        f"/api/projects/{project.id}/bundles",
        json={
            "name": "Too large",
            "execution_environment_id": str(environment.id),
            "version": "1.0.0",
            "entrypoint": "run.py",
            "requested_disk_mb": 999999,
        },
    )
    assert response.status_code == 422


def test_source_path_is_not_client_controlled(client, project, environment):
    response = client.post(
        f"/api/projects/{project.id}/bundles",
        json={
            "name": "Path test",
            "execution_environment_id": str(environment.id),
            "version": "1.0.0",
            "entrypoint": "run.py",
            "source_path": "../../etc",
        },
    )
    assert response.status_code == 201
    # The field is internal; extra client input is ignored.
    assert response.json()["source_path"] == ""
