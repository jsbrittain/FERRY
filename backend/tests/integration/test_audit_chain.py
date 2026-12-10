"""Integration tests for the audit hash chain and its append-only trigger."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models.audit_event import AuditEventType
from app.services.audit_chain import verify_audit_chain
from app.services.audit_service import create_audit_event


def _append(db_session, admin_user, count: int = 3):
    events = []
    for index in range(count):
        event = create_audit_event(
            db_session,
            event_type=AuditEventType.PROJECT_CREATED,
            actor_id=admin_user.id,
            resource_type="project",
            resource_id=admin_user.id,
            metadata={"index": index},
        )
        db_session.add(event)
        events.append(event)
    db_session.commit()
    return events


class TestAuditChain:
    def test_appends_a_verifiable_chain(self, db_session, admin_user):
        events = _append(db_session, admin_user, 3)

        report = verify_audit_chain(db_session)

        assert report.ok, report.describe()
        assert report.checked >= 3
        sequences = [event.sequence for event in events]
        assert sequences == sorted(sequences)
        assert len(set(sequences)) == 3

    def test_trigger_refuses_update_and_delete(self, db_session, admin_user):
        events = _append(db_session, admin_user, 1)

        with pytest.raises(DBAPIError, match="append-only"):
            db_session.execute(
                text("UPDATE audit_events SET resource_type = 'x' WHERE id = :id"),
                {"id": events[0].id},
            )
        db_session.rollback()

        with pytest.raises(DBAPIError, match="append-only"):
            db_session.execute(
                text("DELETE FROM audit_events WHERE id = :id"),
                {"id": events[0].id},
            )
        db_session.rollback()

    def test_tampering_is_detected(self, db_session, admin_user):
        events = _append(db_session, admin_user, 2)
        target = events[0]

        # The trigger is the prevention layer. Disable it to prove the
        # detection layer works on its own: this is what a database owner
        # would have to do, and what verification is for.
        db_session.execute(
            text(
                "ALTER TABLE audit_events DISABLE TRIGGER audit_events_no_update_delete"
            )
        )
        db_session.execute(
            text("UPDATE audit_events SET event_metadata = :m WHERE id = :id"),
            {"m": '{"index": "rewritten"}', "id": target.id},
        )
        db_session.commit()

        report = verify_audit_chain(db_session)
        assert not report.ok
        assert report.problem_event_id == target.id

        # Put it back and confirm the chain verifies again, then restore the
        # trigger so the remaining tests see the real schema.
        db_session.execute(
            text("UPDATE audit_events SET event_metadata = :m WHERE id = :id"),
            {"m": '{"index": 0}', "id": target.id},
        )
        db_session.execute(
            text(
                "ALTER TABLE audit_events ENABLE TRIGGER audit_events_no_update_delete"
            )
        )
        db_session.commit()

        assert verify_audit_chain(db_session).ok
