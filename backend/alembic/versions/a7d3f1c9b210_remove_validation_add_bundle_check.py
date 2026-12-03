"""remove validation, add bundle check status

Validation executed the analysis before approval. It is replaced by a static
check that runs as part of the build, so the check outcome lives on the bundle
and the ValidationRequest table is gone.

Revision ID: a7d3f1c9b210
Revises: f4c2b8d1a9e3
Create Date: 2026-12-02
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "a7d3f1c9b210"
down_revision: Union[str, None] = "f4c2b8d1a9e3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    check_status = sa.Enum(
        "not_checked",
        "pending",
        "passed",
        "failed",
        name="bundle_check_status",
    )
    check_status.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "analysis_bundles",
        sa.Column(
            "check_status",
            check_status,
            nullable=False,
            server_default="not_checked",
        ),
    )
    op.add_column(
        "analysis_bundles",
        sa.Column("check_log", sa.Text(), nullable=False, server_default=""),
    )

    op.execute("ALTER TYPE audit_event_type ADD VALUE IF NOT EXISTS 'bundle.returned'")

    op.drop_table("validation_requests")
    op.execute("DROP TYPE IF EXISTS validation_request_status")

    op.drop_column("execution_environments", "validation_setup_command")


def downgrade() -> None:
    op.add_column(
        "execution_environments",
        sa.Column("validation_setup_command", sa.Text(), nullable=True),
    )

    validation_request_status = sa.Enum(
        "pending",
        "running",
        "completed",
        "failed",
        "cancelled",
        name="validation_request_status",
    )
    validation_request_status.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "validation_requests",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", sa.UUID(as_uuid=True), nullable=False),
        sa.Column("analysis_bundle_id", sa.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("parameter_overrides", sa.JSON(), nullable=False),
        sa.Column("status", validation_request_status, nullable=False),
        sa.Column("log", sa.Text(), nullable=False),
        sa.Column("output_files", sa.JSON(), nullable=False),
        sa.Column("bundle_content_hash", sa.String(length=64), nullable=False),
        sa.Column("requested_by_id", sa.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )

    op.drop_column("analysis_bundles", "check_log")
    op.drop_column("analysis_bundles", "check_status")
    sa.Enum(name="bundle_check_status").drop(op.get_bind(), checkfirst=True)
