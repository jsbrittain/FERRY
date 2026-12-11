"""audit integrity

Adds the privilege-change event types and a stable ordering index.

PostgreSQL cannot remove an enum value without rewriting the type and every
dependent column, so downgrade leaves the new event types in place and only
drops the index.

Revision ID: audit_integrity
Revises: session_idle_timeout
Create Date: 2026-12-11 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "audit_integrity"
down_revision: Union[str, None] = "session_idle_timeout"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_EVENT_TYPES = (
    "user.role.changed",
    "user.capability.granted",
    "user.capability.revoked",
    "user.password.changed",
)


def upgrade() -> None:
    for value in _NEW_EVENT_TYPES:
        op.execute(f"ALTER TYPE audit_event_type ADD VALUE IF NOT EXISTS '{value}'")
    op.create_index(
        "ix_audit_events_occurred_at_sequence",
        "audit_events",
        ["occurred_at", "sequence"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_audit_events_occurred_at_sequence", table_name="audit_events"
    )
    # Enum values are intentionally retained.
