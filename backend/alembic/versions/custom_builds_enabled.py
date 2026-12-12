"""custom builds setting

Adds the ``custom_builds_enabled`` platform setting key. The setting defaults to
false; custom builds also require the grant-only ``build.customize`` capability.

Revision ID: custom_builds_enabled
Revises: outputs_declaration
Create Date: 2026-12-12 00:00:00.000000
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "custom_builds_enabled"
down_revision: Union[str, None] = "outputs_declaration"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE platform_setting_key ADD VALUE IF NOT EXISTS "
        "'custom_builds_enabled'"
    )


def downgrade() -> None:
    # Enum values are intentionally retained.
    pass
