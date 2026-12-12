import io
import zipfile

import pytest

from app.models.analysis_bundle import AnalysisBundle, BuildStrategy
from app.models.execution_environment import ExecutionEnvironment
from app.models.platform_setting import SettingKey
from app.models.project import Project
from app.models.project_membership import ProjectMembership
from app.services.platform_settings_service import set_setting


@pytest.fixture(autouse=True)
def _reset_custom_build_setting(db_session):
    yield
    set_setting(db_session, SettingKey.CUSTOM_BUILDS_ENABLED, "false")


@pytest.fixture
def project(db_session, admin_user):
    project = Project(name="Custom Build Project", owner_id=admin_user.id)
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
        identifier="custom-build-env",
        name="Custom Build Environment",
        runtime="python-3.13",
        description="Test environment",
        status="active",
    )
    db_session.add(env)
    db_session.commit()
    db_session.refresh(env)
    return env


def _zip(files: dict[str, str]) -> io.BytesIO:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    buffer.seek(0)
    return buffer


def _create_bundle(client, project, environment, strategy="custom"):
    return client.post(
        f"/api/projects/{project.id}/bundles",
        json={
            "name": "Custom bundle",
            "execution_environment_id": str(environment.id),
            "version": "1.0.0",
            "entrypoint": "run.py",
            "build_strategy": strategy,
        },
    )


def _upload(client, project, environment, dockerfile):
    return client.post(
        f"/api/projects/{project.id}/bundles/upload",
        files={
            "file": (
                "bundle.zip",
                _zip(
                    {
                        "run.py": "print('ok')\n",
                        "requirements.txt": "",
                        "Dockerfile": dockerfile,
                    }
                ),
                "application/zip",
            )
        },
        data={
            "name": "Uploaded custom bundle",
            "execution_environment_id": str(environment.id),
            "version": "1.0.0",
            "entrypoint": "run.py",
            "build_strategy": "custom",
        },
    )


def test_admin_can_enable_custom_builds(client):
    assert client.get("/api/platform-defaults").json()["custom_builds_enabled"] is False

    response = client.put(
        "/api/admin/settings/custom_builds_enabled",
        json={"value": "true"},
    )

    assert response.status_code == 200
    assert response.json()["value"] == "true"
    assert client.get("/api/platform-defaults").json()["custom_builds_enabled"] is True


def test_custom_build_is_disabled_by_default(
    client, db_session, project, execution_environment
):
    set_setting(db_session, SettingKey.CUSTOM_BUILDS_ENABLED, "false")

    response = _create_bundle(client, project, execution_environment)

    assert response.status_code == 403
    assert "disabled" in response.json()["detail"].lower()


def test_enabling_custom_builds_allows_the_capable_user(
    client, db_session, project, execution_environment
):
    set_setting(db_session, SettingKey.CUSTOM_BUILDS_ENABLED, "true")

    response = _create_bundle(client, project, execution_environment)

    assert response.status_code == 201
    assert response.json()["build_strategy"] == "custom"


def test_capability_is_still_required_when_enabled(
    researcher_client, researcher_user, db_session, project, execution_environment
):
    set_setting(db_session, SettingKey.CUSTOM_BUILDS_ENABLED, "true")
    db_session.add(
        ProjectMembership(
            project_id=project.id,
            user_id=researcher_user.id,
            created_by_id=project.owner_id,
        )
    )
    db_session.commit()

    response = _create_bundle(researcher_client, project, execution_environment)

    assert response.status_code == 403


def test_invalid_custom_dockerfile_is_rejected(
    client, db_session, project, execution_environment
):
    set_setting(db_session, SettingKey.CUSTOM_BUILDS_ENABLED, "true")

    response = _upload(
        client,
        project,
        execution_environment,
        "FROM nginx:latest\n",
    )

    assert response.status_code == 422
    assert "FROM ${BASE_IMAGE}" in response.json()["detail"]


def test_valid_custom_dockerfile_is_accepted(
    client, db_session, project, execution_environment
):
    set_setting(db_session, SettingKey.CUSTOM_BUILDS_ENABLED, "true")

    response = _upload(
        client,
        project,
        execution_environment,
        "ARG BASE_IMAGE\nFROM ${BASE_IMAGE}\n",
    )

    assert response.status_code == 201
    assert response.json()["build_strategy"] == "custom"


def test_disabling_custom_builds_blocks_editing_existing_custom_bundles(
    client, db_session, project, execution_environment
):
    set_setting(db_session, SettingKey.CUSTOM_BUILDS_ENABLED, "true")
    bundle = AnalysisBundle(
        project_id=project.id,
        created_by_id=project.owner_id,
        execution_environment_id=execution_environment.id,
        name="Existing custom bundle",
        version="1.0.0",
        entrypoint="run.py",
        build_strategy=BuildStrategy.CUSTOM,
    )
    db_session.add(bundle)
    db_session.commit()
    db_session.refresh(bundle)

    set_setting(db_session, SettingKey.CUSTOM_BUILDS_ENABLED, "false")

    response = client.put(
        f"/api/projects/{project.id}/bundles/{bundle.id}",
        json={"name": "Renamed"},
    )

    assert response.status_code == 403
    assert "disabled" in response.json()["detail"].lower()


def test_disabled_custom_bundle_can_switch_to_institutional(
    client, db_session, project, execution_environment
):
    set_setting(db_session, SettingKey.CUSTOM_BUILDS_ENABLED, "true")
    bundle = AnalysisBundle(
        project_id=project.id,
        created_by_id=project.owner_id,
        execution_environment_id=execution_environment.id,
        name="Existing custom bundle",
        version="1.0.0",
        entrypoint="run.py",
        build_strategy=BuildStrategy.CUSTOM,
    )
    db_session.add(bundle)
    db_session.commit()
    db_session.refresh(bundle)

    set_setting(db_session, SettingKey.CUSTOM_BUILDS_ENABLED, "false")

    response = client.put(
        f"/api/projects/{project.id}/bundles/{bundle.id}",
        json={"build_strategy": "institutional"},
    )

    assert response.status_code == 200
    assert response.json()["build_strategy"] == "institutional"
