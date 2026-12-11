"""build sandbox policy on build requests

Records the sandbox policy a build ran under (daemon, network, limits) as
provenance. Additive, with a server default, so existing rows need no backfill.

Revision ID: build_policy
Revises: audit_hash_chain
Create Date: 2026-12-11 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "build_policy"
down_revision: Union[str, None] = "audit_hash_chain"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "build_requests",
        sa.Column(
            "build_policy",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )


def downgrade() -> None:
    op.drop_column("build_requests", "build_policy")
