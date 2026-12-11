"""execution image provenance

Adds the built image's content digest and the resolved dependency set captured
after the build. Additive, with server defaults, so existing images keep
working; execution skips digest verification when the digest is empty.

Revision ID: execution_image_provenance
Revises: build_policy
Create Date: 2026-12-11 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "execution_image_provenance"
down_revision: Union[str, None] = "build_policy"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "execution_images",
        sa.Column(
            "image_digest",
            sa.String(length=71),
            nullable=False,
            server_default="",
        ),
    )
    op.add_column(
        "execution_images",
        sa.Column(
            "resolved_dependencies",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )


def downgrade() -> None:
    op.drop_column("execution_images", "resolved_dependencies")
    op.drop_column("execution_images", "image_digest")
