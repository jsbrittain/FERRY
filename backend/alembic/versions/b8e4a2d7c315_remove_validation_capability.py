"""remove the validation.run capability

The capability was only used to authorise validation runs, which no longer
exist. Removing it from the Python enum leaves stale rows behind, and reading a
row whose value is unknown to the enum raises on materialisation.

Revision ID: b8e4a2d7c315
Revises: a7d3f1c9b210
Create Date: 2026-12-02
"""

from typing import Sequence, Union

from alembic import op

revision: str = "b8e4a2d7c315"
down_revision: Union[str, None] = "a7d3f1c9b210"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DELETE FROM user_capabilities WHERE capability_name = 'validation.run'")
    op.execute("DELETE FROM role_capabilities WHERE capability_name = 'validation.run'")
    op.execute("DELETE FROM capabilities WHERE name = 'validation.run'")


def downgrade() -> None:
    op.execute(
        "INSERT INTO capabilities (name) VALUES ('validation.run') "
        "ON CONFLICT DO NOTHING"
    )
    op.execute(
        "INSERT INTO role_capabilities (role_id, capability_name) "
        "SELECT id, 'validation.run' FROM roles WHERE name = 'researcher' "
        "ON CONFLICT DO NOTHING"
    )
