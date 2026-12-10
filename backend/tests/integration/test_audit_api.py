"""Integration tests for the audit event query API."""

import uuid

import pytest

from app.models.audit_event import AuditEventType
from app.models.project import Project
from app.services.audit_service import create_audit_event


@pytest.fixture
def project(db_session, admin_user):
    p = Project(name="Audit API Project", owner_id=admin_user.id)
    db_session.add(p)
    db_session.commit()
    db_session.refresh(p)
    return p


def _seed_audit_events(db_session, user_id, project_id):
    # Through the service, so the events carry their place in the hash chain.
    for event_type, resource_type, resource_id, metadata in (
        (
            AuditEventType.PROJECT_CREATED,
            "project",
            project_id,
            {"project_name": "Test Project"},
        ),
        (
            AuditEventType.BUNDLE_SUBMITTED,
            "analysis_bundle",
            uuid.uuid4(),
            {"bundle_name": "Analysis v1"},
        ),
        (
            AuditEventType.BUNDLE_APPROVED,
            "analysis_bundle",
            uuid.uuid4(),
            {"bundle_name": "Analysis v2"},
        ),
    ):
        create_audit_event(
            db_session,
            event_type=event_type,
            actor_id=user_id,
            project_id=project_id,
            resource_type=resource_type,
            resource_id=resource_id,
            metadata=metadata,
        )
    db_session.commit()


class TestAuditEventQuery:
    def test_list_all_events(self, db_session, admin_user, client, project):
        _seed_audit_events(db_session, admin_user.id, project.id)

        response = client.get("/api/admin/audit-events")

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 3
        assert len(data["items"]) == 3

    def test_filter_by_event_type(self, db_session, admin_user, client, project):
        _seed_audit_events(db_session, admin_user.id, project.id)

        response = client.get(
            "/api/admin/audit-events", params={"event_type": "bundle.submitted"}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["event_type"] == "bundle.submitted"

    def test_filter_by_project_id(self, db_session, admin_user, client, project):
        _seed_audit_events(db_session, admin_user.id, project.id)

        response = client.get(
            "/api/admin/audit-events", params={"project_id": str(project.id)}
        )

        assert response.status_code == 200
        data = response.json()
        for item in data["items"]:
            assert item["project_id"] == str(project.id)

    def test_filter_by_actor(
        self, db_session, admin_user, client, moderator_user, project
    ):
        _seed_audit_events(db_session, admin_user.id, project.id)
        _seed_audit_events(db_session, moderator_user.id, project.id)

        response = client.get(
            "/api/admin/audit-events", params={"actor_id": str(admin_user.id)}
        )

        assert response.status_code == 200
        data = response.json()
        for item in data["items"]:
            assert item["actor_id"] == str(admin_user.id)

    def test_filter_by_resource(self, db_session, admin_user, client, project):
        bundle_id = uuid.uuid4()

        create_audit_event(
            db_session,
            event_type=AuditEventType.BUNDLE_APPROVED,
            actor_id=admin_user.id,
            project_id=project.id,
            resource_type="analysis_bundle",
            resource_id=bundle_id,
        )
        db_session.commit()

        response = client.get(
            "/api/admin/audit-events",
            params={
                "resource_type": "analysis_bundle",
                "resource_id": str(bundle_id),
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["resource_id"] == str(bundle_id)

    def test_pagination(self, db_session, admin_user, client, project):
        for i in range(5):
            create_audit_event(
                db_session,
                event_type=AuditEventType.PROJECT_CREATED,
                actor_id=admin_user.id,
                project_id=project.id,
                resource_type="project",
                resource_id=project.id,
                metadata={"project_name": f"Project {i}"},
            )
        db_session.commit()

        response = client.get(
            "/api/admin/audit-events", params={"limit": 2, "offset": 0}
        )

        assert response.status_code == 200
        data = response.json()
        assert len(data["items"]) == 2
        assert data["total"] == 5
        assert data["limit"] == 2
        assert data["offset"] == 0

    def test_actor_info_returned(self, db_session, admin_user, client, project):
        create_audit_event(
            db_session,
            event_type=AuditEventType.PROJECT_CREATED,
            actor_id=admin_user.id,
            project_id=project.id,
            resource_type="project",
            resource_id=project.id,
            metadata={"project_name": "Test"},
        )
        db_session.commit()

        response = client.get("/api/admin/audit-events")

        assert response.status_code == 200
        data = response.json()
        item = data["items"][0]
        assert item["actor_id"] == str(admin_user.id)
        assert item["actor_display_name"] == admin_user.display_name
        assert item["actor_email"] == admin_user.email

    def test_unauthenticated_user_rejected(self, anon_client):
        response = anon_client.get("/api/admin/audit-events")
        assert response.status_code == 401

    def test_unauthorised_researcher_rejected(self, db_session, researcher_client):
        response = researcher_client.get("/api/admin/audit-events")
        assert response.status_code == 403
