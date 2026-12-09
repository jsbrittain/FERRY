"""per-image platform pins

Adds ``analysis_bundles.image_platforms``: the per-image platform declarations
from ``ferry.yml``. Additive, with a server default, so existing bundles need no
backfill and keep resolving exactly as before.

Revision ID: per_image_platforms
Revises: baseline_2026_12
Create Date: 2026-12-09 20:05:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "per_image_platforms"
down_revision: Union[str, None] = "baseline_2026_12"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "analysis_bundles",
        sa.Column(
            "image_platforms",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )


def downgrade() -> None:
    op.drop_column("analysis_bundles", "image_platforms")
