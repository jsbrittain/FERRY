"""add runtime_digest to execution_environments

Records the digest of a built execution-environment runtime image so it can
participate in the build cache key. A runtime rebuilt under the same tag would
otherwise leave cached execution images stale.

Revision ID: e3f1a9c72b40
Revises: c2f1a4b6d8e0
Create Date: 2026-12-02
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "e3f1a9c72b40"
down_revision: Union[str, None] = "c2f1a4b6d8e0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "execution_environments",
        sa.Column(
            "runtime_digest",
            sa.String(length=255),
            nullable=False,
            server_default="",
        ),
    )


def downgrade() -> None:
    op.drop_column("execution_environments", "runtime_digest")
