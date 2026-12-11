"""The outputs.yml declaration carried with an Analysis Bundle."""

import pytest

from app.models.execution_environment import ExecutionEnvironment
from app.models.project import Project
from app.models.project_membership import ProjectMembership


@pytest.fixture
def project(db_session, admin_user):
    project = Project(name="Outputs Declaration", owner_id=admin_user.id)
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
def execution_environment(db_session):
    env = ExecutionEnvironment(
        identifier="outputs-declaration-env",
        name="Outputs Declaration Environment",
        runtime="python-3.13",
        description="Test environment",
        status="active",
    )
    db_session.add(env)
    db_session.commit()
    db_session.refresh(env)
    return env


def _create_bundle(client, project, execution_environment):
    response = client.post(
        f"/api/projects/{project.id}/bundles",
        json={
            "name": "Outputs declaration",
            "execution_environment_id": str(execution_environment.id),
            "version": "1.0.0",
            "entrypoint": "run.py",
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def _upload(client, project, bundle_id, content, name="outputs.yml"):
    return client.post(
        f"/api/projects/{project.id}/bundles/{bundle_id}/files/single",
        files={"file": (name, content, "text/plain")},
    )


def test_outputs_yml_is_stored_on_the_bundle(client, project, execution_environment):
    bundle_id = _create_bundle(client, project, execution_environment)

    response = _upload(
        client,
        project,
        bundle_id,
        b"outputs:\n  - summary.csv\n  - figures/plot.png\n",
    )
    assert response.status_code == 200

    bundle = client.get(f"/api/projects/{project.id}/bundles/{bundle_id}").json()
    assert bundle["outputs"] == ["summary.csv", "figures/plot.png"]
    assert bundle["outputs_declared"] is True


def test_empty_declaration_is_recorded(client, project, execution_environment):
    bundle_id = _create_bundle(client, project, execution_environment)

    assert _upload(client, project, bundle_id, b"outputs: []\n").status_code == 200

    bundle = client.get(f"/api/projects/{project.id}/bundles/{bundle_id}").json()
    assert bundle["outputs"] == []
    assert bundle["outputs_declared"] is True


def test_another_file_does_not_clear_the_declaration(
    client, project, execution_environment
):
    bundle_id = _create_bundle(client, project, execution_environment)
    assert (
        _upload(client, project, bundle_id, b"outputs:\n  - summary.csv\n").status_code
        == 200
    )

    assert (
        _upload(
            client,
            project,
            bundle_id,
            b"print('hello')\n",
            name="run.py",
        ).status_code
        == 200
    )

    bundle = client.get(f"/api/projects/{project.id}/bundles/{bundle_id}").json()
    assert bundle["outputs"] == ["summary.csv"]
    assert bundle["outputs_declared"] is True


def test_deleting_the_declaration_clears_it(client, project, execution_environment):
    bundle_id = _create_bundle(client, project, execution_environment)
    assert (
        _upload(client, project, bundle_id, b"outputs:\n  - summary.csv\n").status_code
        == 200
    )

    response = client.delete(
        f"/api/projects/{project.id}/bundles/{bundle_id}/files/outputs.yml"
    )
    assert response.status_code == 200

    bundle = client.get(f"/api/projects/{project.id}/bundles/{bundle_id}").json()
    assert bundle["outputs"] == []
    assert bundle["outputs_declared"] is False


def test_malformed_declaration_fails_submission(client, project, execution_environment):
    bundle_id = _create_bundle(client, project, execution_environment)

    # A later single-file upload is allowed to be malformed so the researcher
    # can keep editing; submission is where it must be valid.
    assert (
        _upload(client, project, bundle_id, b"outputs: ../secret.csv\n").status_code
        == 200
    )

    response = client.post(f"/api/projects/{project.id}/bundles/{bundle_id}/submit")

    assert response.status_code == 422
    assert "outputs.yml" in response.json()["detail"]

    bundle = client.get(f"/api/projects/{project.id}/bundles/{bundle_id}").json()
    assert bundle["status"] == "draft"
