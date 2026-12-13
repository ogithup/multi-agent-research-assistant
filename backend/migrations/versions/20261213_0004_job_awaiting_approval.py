"""research_jobs: 'awaiting_approval' status for plan approval (FR-03, S3-MU-3)

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-13
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = "status IN ('queued', 'running', 'completed', 'failed', 'cancelled')"
_NEW = "status IN ('queued', 'running', 'awaiting_approval', 'completed', 'failed', 'cancelled')"


def upgrade() -> None:
    with op.batch_alter_table("research_jobs") as batch:
        batch.drop_constraint(op.f("ck_research_jobs_status_valid"), type_="check")
        batch.alter_column("status", existing_type=sa.String(length=16), type_=sa.String(length=32))
        batch.create_check_constraint("status_valid", _NEW)


def downgrade() -> None:
    # Paused jobs cannot be represented in the old schema: cancel them.
    op.execute("UPDATE research_jobs SET status = 'cancelled' WHERE status = 'awaiting_approval'")
    with op.batch_alter_table("research_jobs") as batch:
        batch.drop_constraint(op.f("ck_research_jobs_status_valid"), type_="check")
        batch.alter_column("status", existing_type=sa.String(length=32), type_=sa.String(length=16))
        batch.create_check_constraint("status_valid", _OLD)
