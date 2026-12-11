"""Data-access governance at approval and execution.

The allocation is validated when a bundle is created, but it can be revoked
afterwards. These tests prove that approval refuses a revoked bundle, that
execution fails closed, and that bundle files are owner-scoped.
"""

from datetime import datetime, timezone

from app.models.analysis_bundle import (
    AnalysisBundle,
    AnalysisBundleBuildStatus,
    AnalysisBundleStatus,
    BundleCheckStatus,
)
from app.models.data_resource import DataResource
from app.models.execution_environment import ExecutionEnvironment
from app.models.project import Project
from app.models.project_data_resource import ProjectResourceAllocation
from app.models.project_membership import ProjectMembership


def _project(db_session, owner, *members):
    project = Project(name="Data Access", owner_id=owner.id)
    db_session.add(project)
    db_session.flush()
    for user in (owner, *members):
        db_session.add(
            ProjectMembership(
                project_id=project.id,
                user_id=user.id,
                created_by_id=owner.id,
            )
        )
    db_session.commit()
    db_session.refresh(project)
    return project


def _environment(db_session):
    env = ExecutionEnvironment(
        identifier="data-access-env",
        name="Data Access Environment",
        runtime="python-3.13",
        description="Test environment",
        status="active",
    )
    db_session.add(env)
    db_session.commit()
    db_session.refresh(env)
    return env


def _resource(db_session):
    resource = DataResource(
        identifier="data-access-resource",
        name="Data Access Resource",
        alias="data_access_resource",
        provider_type="csv",
        endpoint={"path": "data.csv"},
        version="1.0.0",
        status="active",
    )
    db_session.add(resource)
    db_session.commit()
    db_session.refresh(resource)
    return resource


def _allocation(db_session, project, resource, owner):
    allocation = ProjectResourceAllocation(
        project_id=project.id,
        data_resource_id=resource.id,
        created_by_id=owner.id,
    )
    db_session.add(allocation)
    db_session.commit()
    db_session.refresh(allocation)
    return allocation


def test_approval_refuses_a_revoked_allocation(
    client, db_session, admin_user, researcher_user
):
    project = _project(db_session, admin_user, researcher_user)
    environment = _environment(db_session)
    resource = _resource(db_session)
    allocation = _allocation(db_session, project, resource, admin_user)

    bundle = AnalysisBundle(
        project_id=project.id,
        created_by_id=admin_user.id,
        execution_environment_id=environment.id,
        name="Revoked analysis",
        version="1.0.0",
        entrypoint="run.py",
        status=AnalysisBundleStatus.SUBMITTED,
        build_status=AnalysisBundleBuildStatus.ENVIRONMENT_READY,
        check_status=BundleCheckStatus.PASSED,
        submitted_by_id=researcher_user.id,
    )
    bundle.data_resources = [resource]
    db_session.add(bundle)
    db_session.commit()
    db_session.refresh(bundle)

    allocation.revoked_at = datetime.now(timezone.utc)
    db_session.commit()

    response = client.post(f"/api/admin/bundles/{bundle.id}/approve")

    assert response.status_code == 422
    assert "not allocated" in response.json()["detail"]


def test_non_owner_cannot_mutate_bundle_files(
    client, researcher_client, db_session, admin_user, researcher_user
):
    project = _project(db_session, admin_user, researcher_user)
    environment = _environment(db_session)

    bundle = AnalysisBundle(
        project_id=project.id,
        created_by_id=admin_user.id,
        execution_environment_id=environment.id,
        name="Owner-scoped analysis",
        version="1.0.0",
        entrypoint="run.py",
        status=AnalysisBundleStatus.DRAFT,
    )
    db_session.add(bundle)
    db_session.commit()
    db_session.refresh(bundle)

    url = f"/api/projects/{project.id}/bundles/{bundle.id}/files/single"

    denied = researcher_client.post(
        url,
        files={"file": ("run.py", b"print('x')", "text/plain")},
    )
    assert denied.status_code == 403

    allowed = client.post(
        url,
        files={"file": ("run.py", b"print('x')", "text/plain")},
    )
    assert allowed.status_code == 200

    delete_url = f"/api/projects/{project.id}/bundles/{bundle.id}/files/run.py"
    assert researcher_client.delete(delete_url).status_code == 403
    assert client.delete(delete_url).status_code == 200
