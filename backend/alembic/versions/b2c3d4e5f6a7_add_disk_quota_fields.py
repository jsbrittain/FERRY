"""add per-bundle and per-execution disk quota fields

The bundle carries the researcher's request and the moderator's approved
runtime scratch quota. The execution request snapshots the approved value so a
later moderation change cannot alter an in-flight run.

Revision ID: b2c3d4e5f6a7
Revises: 9c4e2a7b1d60
Create Date: 2026-12-04
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, None] = "9c4e2a7b1d60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "analysis_bundles",
        sa.Column(
            "requested_disk_mb",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "analysis_bundles",
        sa.Column("approved_disk_mb", sa.Integer(), nullable=True),
    )
    op.add_column(
        "execution_requests",
        sa.Column(
            "disk_limit_mb",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )


def downgrade() -> None:
    op.drop_column("execution_requests", "disk_limit_mb")
    op.drop_column("analysis_bundles", "approved_disk_mb")
    op.drop_column("analysis_bundles", "requested_disk_mb")
