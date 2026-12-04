"""add execution image platform provenance

The execution image records the resolved platform and registry digest of every
declared task image. This is what lets execution enable the Sysbox binfmt helper
when a foreign-architecture image was approved, and what makes the actual
platform visible in audit and released output metadata.

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-05
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "execution_images",
        sa.Column(
            "platforms",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )
    op.add_column(
        "execution_images",
        sa.Column(
            "image_digests",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )
    op.add_column(
        "execution_images",
        sa.Column(
            "emulated_platforms",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
    )


def downgrade() -> None:
    op.drop_column("execution_images", "emulated_platforms")
    op.drop_column("execution_images", "image_digests")
    op.drop_column("execution_images", "platforms")
