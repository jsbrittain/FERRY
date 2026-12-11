"""outputs declaration

Adds ``analysis_bundles.outputs_declared`` so the release policy can distinguish
"declared no outputs" from "did not declare outputs". Existing bundles with a
non-empty outputs list are backfilled as declared.

Revision ID: outputs_declaration
Revises: output_release_policy
Create Date: 2026-12-11 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "outputs_declaration"
down_revision: Union[str, None] = "output_release_policy"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "analysis_bundles",
        sa.Column(
            "outputs_declared",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.execute(
        "UPDATE analysis_bundles SET outputs_declared = true "
        "WHERE json_array_length(outputs) > 0"
    )


def downgrade() -> None:
    op.drop_column("analysis_bundles", "outputs_declared")
