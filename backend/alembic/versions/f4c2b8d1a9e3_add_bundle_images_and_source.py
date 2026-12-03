"""add declared images and source provenance to analysis_bundles

Nextflow bundles declare their container images in ferry.yml. Parsing that at
upload makes the image set reviewable state rather than a file inside the zip,
and records where the workflow came from.

Revision ID: f4c2b8d1a9e3
Revises: e3f1a9c72b40
Create Date: 2026-12-02
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "f4c2b8d1a9e3"
down_revision: Union[str, None] = "e3f1a9c72b40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "analysis_bundles",
        sa.Column(
            "images",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
    )
    op.add_column(
        "analysis_bundles",
        sa.Column("source_repo", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "analysis_bundles",
        sa.Column(
            "source_commit", sa.String(length=64), nullable=False, server_default=""
        ),
    )


def downgrade() -> None:
    op.drop_column("analysis_bundles", "source_commit")
    op.drop_column("analysis_bundles", "source_repo")
    op.drop_column("analysis_bundles", "images")
