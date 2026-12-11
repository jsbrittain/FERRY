"""Hash chain over the audit ledger.

Every audit event carries its position in the ledger and a hash of its own
contents linked to its predecessor. Editing or removing an event breaks the
chain at that point, and verification reports where.

This detects tampering; it does not prevent it. A database owner can recompute
the whole chain — closing that gap needs checkpoints signed with a key held
outside the database, which is deliberately not attempted here.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

# The chain is appended under a transaction-scoped advisory lock so concurrent
# writers cannot both read the same predecessor. Any constant works, provided
# every writer uses the same one.
CHAIN_LOCK_KEY = 8_145_000_001

GENESIS_HASH = ""


def _isoformat(value: datetime) -> str:
    """UTC, microsecond precision, Z suffix — stable across processes."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def canonical_payload(event) -> str:
    """The exact bytes a hash is computed over.

    Field order is fixed by ``sort_keys``; values are normalised so the same
    event hashes identically in the service, the migration and the verifier.
    """
    event_type = event.event_type
    if hasattr(event_type, "value"):
        event_type = event_type.value
    payload = {
        "sequence": int(event.sequence),
        "event_type": str(event_type),
        "actor_id": str(event.actor_id),
        "project_id": str(event.project_id) if event.project_id else None,
        "resource_type": event.resource_type,
        "resource_id": str(event.resource_id),
        "event_metadata": event.event_metadata or {},
        "occurred_at": _isoformat(event.occurred_at),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def compute_hash(previous_hash: str, payload: str) -> str:
    return hashlib.sha256(f"{previous_hash}\n{payload}".encode("utf-8")).hexdigest()


def hash_event(event) -> str:
    return compute_hash(event.previous_hash or GENESIS_HASH, canonical_payload(event))


@dataclass(frozen=True)
class ChainReport:
    ok: bool
    total: int
    checked: int
    problem: str | None = None
    problem_event_id: uuid.UUID | None = None

    def describe(self) -> str:
        if self.ok:
            return f"Audit chain intact: {self.checked} event(s) verified."
        return (
            f"Audit chain BROKEN after {self.checked} of {self.total} event(s): "
            f"{self.problem} (event {self.problem_event_id})"
        )


def verify_chain(
    events,
    *,
    expected_sequence: int | None = None,
    expected_hash: str | None = None,
) -> ChainReport:
    """Verify an already-ordered sequence of events.

    Pure: takes whatever the caller has loaded, so the ordering rule — by
    ``sequence`` — is the caller's responsibility and is itself checked here.
    An anchored sequence/hash, when supplied, must appear at that position.
    """
    previous = GENESIS_HASH
    checked = 0
    total = len(events)

    for index, event in enumerate(events, start=1):
        if event.sequence != index:
            return ChainReport(
                ok=False,
                total=total,
                checked=checked,
                problem=f"expected sequence {index}, found {event.sequence}",
                problem_event_id=event.id,
            )
        if (event.previous_hash or GENESIS_HASH) != previous:
            return ChainReport(
                ok=False,
                total=total,
                checked=checked,
                problem="previous_hash does not match the preceding event",
                problem_event_id=event.id,
            )
        expected = compute_hash(previous, canonical_payload(event))
        if event.event_hash != expected:
            return ChainReport(
                ok=False,
                total=total,
                checked=checked,
                problem="event contents do not match the recorded hash",
                problem_event_id=event.id,
            )
        previous = event.event_hash
        checked += 1

    if expected_sequence is not None:
        if expected_sequence < 1 or expected_sequence > total:
            return ChainReport(
                ok=False,
                total=total,
                checked=checked,
                problem=f"anchored sequence {expected_sequence} is not in the ledger",
                problem_event_id=None,
            )
        anchored = events[expected_sequence - 1]
        if expected_hash is not None and anchored.event_hash != expected_hash:
            return ChainReport(
                ok=False,
                total=total,
                checked=checked,
                problem="the anchored hash does not match the event at that sequence",
                problem_event_id=anchored.id,
            )

    return ChainReport(ok=True, total=total, checked=checked)


def verify_audit_chain(
    db,
    *,
    expected_sequence: int | None = None,
    expected_hash: str | None = None,
) -> ChainReport:
    from app.models.audit_event import AuditEvent

    events = db.query(AuditEvent).order_by(AuditEvent.sequence.asc()).all()
    return verify_chain(
        events,
        expected_sequence=expected_sequence,
        expected_hash=expected_hash,
    )
