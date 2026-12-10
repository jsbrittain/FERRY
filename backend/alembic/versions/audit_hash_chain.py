"""audit hash chain

Adds the tamper-evident chain to ``audit_events``: a ledger position, the hash
of each event's contents, and a link to its predecessor. Existing events are
chained in the order they occurred, so the chain is established at upgrade time;
nothing before it is covered.

Also installs a trigger that refuses UPDATE and DELETE. That prevents accidental
or casual modification, and it is what the hash chain detects if someone
disables it.

Revision ID: audit_hash_chain
Revises: per_image_platforms
Create Date: 2026-12-10 15:40:00.000000
"""

import hashlib
import json
from datetime import timezone
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "audit_hash_chain"
down_revision: Union[str, None] = "per_image_platforms"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _canonical_payload(row) -> str:
    """Frozen copy of app.services.audit_chain.canonical_payload.

    Duplicated deliberately: a migration must keep producing the same bytes
    even if the application module changes later.
    """
    occurred_at = row["occurred_at"]
    if occurred_at.tzinfo is None:
        occurred_at = occurred_at.replace(tzinfo=timezone.utc)
    payload = {
        "sequence": int(row["sequence"]),
        "event_type": str(row["event_type"]),
        "actor_id": str(row["actor_id"]),
        "project_id": str(row["project_id"]) if row["project_id"] else None,
        "resource_type": row["resource_type"],
        "resource_id": str(row["resource_id"]),
        "event_metadata": row["event_metadata"] or {},
        "occurred_at": occurred_at.astimezone(timezone.utc).isoformat(
            timespec="microseconds"
        ),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _chain(existing: list) -> None:
    conn = op.get_bind()
    previous = ""
    for index, row in enumerate(existing, start=1):
        event = dict(row)
        event["sequence"] = index
        payload = _canonical_payload(event)
        digest = hashlib.sha256(f"{previous}\n{payload}".encode("utf-8")).hexdigest()
        conn.execute(
            sa.text(
                "UPDATE audit_events SET sequence = :sequence, "
                "previous_hash = :previous_hash, event_hash = :event_hash "
                "WHERE id = :id"
            ),
            {
                "sequence": index,
                "previous_hash": previous,
                "event_hash": digest,
                "id": row["id"],
            },
        )
        previous = digest


def upgrade() -> None:
    op.add_column("audit_events", sa.Column("sequence", sa.BigInteger(), nullable=True))
    op.add_column(
        "audit_events",
        sa.Column("previous_hash", sa.String(64), nullable=False, server_default=""),
    )
    op.add_column(
        "audit_events",
        sa.Column("event_hash", sa.String(64), nullable=False, server_default=""),
    )

    existing = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT id, event_type, actor_id, project_id, resource_type, "
                "resource_id, event_metadata, occurred_at "
                "FROM audit_events ORDER BY occurred_at, id"
            )
        )
        .mappings()
        .all()
    )
    _chain(existing)

    op.alter_column("audit_events", "sequence", nullable=False)
    op.create_index(
        "ix_audit_events_sequence", "audit_events", ["sequence"], unique=True
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION audit_events_append_only()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only; % is not permitted', TG_OP;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_events_no_update_delete
        BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION audit_events_append_only();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_events_no_update_delete ON audit_events")
    op.execute("DROP FUNCTION IF EXISTS audit_events_append_only()")
    op.drop_index("ix_audit_events_sequence", table_name="audit_events")
    op.drop_column("audit_events", "event_hash")
    op.drop_column("audit_events", "previous_hash")
    op.drop_column("audit_events", "sequence")
