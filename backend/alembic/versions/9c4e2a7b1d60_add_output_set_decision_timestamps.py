"""add output set approval and release timestamps

Retention depends on when an output set was released or rejected, and the
approval/release split is kept as explicit provenance even though approval now
performs the release.

Revision ID: 9c4e2a7b1d60
Revises: f8c3e1d7a205
Create Date: 2026-12-04
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "9c4e2a7b1d60"
down_revision: Union[str, None] = "f8c3e1d7a205"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "output_sets",
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "output_sets",
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
    )

    # Backfill existing decisions with the best available timestamp. The rows
    # predate explicit provenance; updated_at reflects the last transition.
    op.execute(
        "UPDATE output_sets SET approved_at = updated_at "
        "WHERE status IN ('approved', 'released')"
    )
    op.execute(
        "UPDATE output_sets SET released_at = updated_at WHERE status = 'released'"
    )


def downgrade() -> None:
    op.drop_column("output_sets", "released_at")
    op.drop_column("output_sets", "approved_at")
