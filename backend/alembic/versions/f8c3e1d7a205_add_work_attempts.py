"""add attempt counters for builds and executions

Work that was running when the worker stopped is invisible to the poll loop,
which only selects PENDING work. Recovery requeues such work once; the attempt
counter is what distinguishes a first interruption from a task that keeps
killing the worker.

Revision ID: f8c3e1d7a205
Revises: b8e4a2d7c315
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "f8c3e1d7a205"
down_revision: Union[str, None] = "b8e4a2d7c315"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "build_requests",
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "execution_requests",
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("execution_requests", "attempts")
    op.drop_column("build_requests", "attempts")
