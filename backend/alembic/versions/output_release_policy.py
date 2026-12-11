"""output release policy

Adds the deterministic release-policy report to output sets and the audit event
type emitted when a check flags or blocks a release.

Revision ID: output_release_policy
Revises: audit_integrity
Create Date: 2026-12-11 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "output_release_policy"
down_revision: Union[str, None] = "audit_integrity"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "output_sets",
        sa.Column(
            "policy_report",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )
    op.add_column(
        "output_sets",
        sa.Column(
            "policy_version",
            sa.String(length=32),
            nullable=False,
            server_default="",
        ),
    )
    op.execute(
        "ALTER TYPE audit_event_type ADD VALUE IF NOT EXISTS "
        "'output_set.policy_flagged'"
    )


def downgrade() -> None:
    op.drop_column("output_sets", "policy_version")
    op.drop_column("output_sets", "policy_report")
    # Enum values are intentionally retained.
