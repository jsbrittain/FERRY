import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from app.models.audit_event import AuditEventType
from app.services.audit_chain import (
    GENESIS_HASH,
    canonical_payload,
    compute_hash,
    verify_chain,
)


def _event(sequence: int, **overrides):
    event = SimpleNamespace(
        id=uuid.uuid4(),
        sequence=sequence,
        event_type=AuditEventType.PROJECT_CREATED,
        actor_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        resource_type="project",
        resource_id=uuid.uuid4(),
        event_metadata={"name": f"event {sequence}"},
        occurred_at=datetime(2026, 12, 10, 12, 0, sequence, tzinfo=timezone.utc),
        previous_hash=GENESIS_HASH,
        event_hash="",
    )
    for key, value in overrides.items():
        setattr(event, key, value)
    return event


def _chain(count: int = 3):
    events = []
    previous = GENESIS_HASH
    for index in range(1, count + 1):
        event = _event(index, previous_hash=previous)
        event.event_hash = compute_hash(previous, canonical_payload(event))
        previous = event.event_hash
        events.append(event)
    return events


class TestCanonicalPayload:
    def test_metadata_key_order_does_not_change_the_hash(self):
        event = _event(1, event_metadata={"b": 2, "a": 1})
        first = canonical_payload(event)
        event.event_metadata = {"a": 1, "b": 2}
        assert canonical_payload(event) == first

    def test_contents_change_the_payload(self):
        a = _event(1)
        b = _event(1, resource_type="bundle")
        assert canonical_payload(a) != canonical_payload(b)

    def test_hash_covers_the_predecessor(self):
        payload = canonical_payload(_event(2))
        assert compute_hash("", payload) != compute_hash("previous", payload)


class TestVerifyChain:
    def test_empty_ledger_is_intact(self):
        report = verify_chain([])
        assert report.ok
        assert report.checked == 0

    def test_valid_chain(self):
        report = verify_chain(_chain(3))
        assert report.ok
        assert report.checked == 3

    def test_tampered_event_is_reported_at_its_position(self):
        events = _chain(3)
        events[1].event_metadata = {"name": "rewritten"}
        report = verify_chain(events)
        assert not report.ok
        assert report.checked == 1
        assert report.problem_event_id == events[1].id
        assert "contents" in report.problem

    def test_broken_link_is_reported(self):
        events = _chain(3)
        events[2].previous_hash = "0" * 64
        report = verify_chain(events)
        assert not report.ok
        assert "previous_hash" in report.problem

    def test_missing_event_is_reported_as_a_gap(self):
        events = _chain(3)
        del events[1]  # sequence 1, 3
        report = verify_chain(events)
        assert not report.ok
        assert "sequence 2" in report.problem

    def test_reordered_events_are_reported(self):
        events = _chain(3)
        events[1], events[2] = events[2], events[1]
        report = verify_chain(events)
        assert not report.ok
        assert "sequence" in report.problem


class TestAnchoredChain:
    def test_matching_anchor_is_accepted(self):
        events = _chain(3)
        report = verify_chain(
            events,
            expected_sequence=2,
            expected_hash=events[1].event_hash,
        )
        assert report.ok

    def test_mismatched_anchor_is_reported(self):
        events = _chain(3)
        report = verify_chain(
            events,
            expected_sequence=2,
            expected_hash="0" * 64,
        )
        assert not report.ok
        assert "anchored hash" in report.problem

    def test_anchor_outside_the_ledger_is_reported(self):
        report = verify_chain(_chain(2), expected_sequence=5, expected_hash="x")
        assert not report.ok
        assert "not in the ledger" in report.problem
