"""session idle timeout

Adds ``sessions.last_seen_at`` so a session can expire after a period of
inactivity while the absolute lifetime remains bounded by ``created_at``.
Nullable, with existing rows backfilled from ``created_at``.

Revision ID: session_idle_timeout
Revises: execution_image_provenance
Create Date: 2026-12-11 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "session_idle_timeout"
down_revision: Union[str, None] = "execution_image_provenance"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        "UPDATE sessions SET last_seen_at = created_at WHERE last_seen_at IS NULL"
    )


def downgrade() -> None:
    op.drop_column("sessions", "last_seen_at")
