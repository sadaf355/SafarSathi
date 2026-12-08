"""add disruption stacking (stacked flag + created_at ordering)

Revision ID: e5f1a7c9b3d2
Revises: d7e3b9a1c5f2
Create Date: 2026-11-07 10:00:00.000000

Additive only. `stacked` marks a disruption triggered on top of still-active
ones. `created_at` records trigger order (detected_at is the booking's own time
and cannot order two events); existing rows are backfilled from detected_at.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5f1a7c9b3d2"
down_revision: Union[str, Sequence[str], None] = "d7e3b9a1c5f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("disruptions") as batch:
        batch.add_column(sa.Column("stacked", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("created_at", sa.DateTime(), nullable=True))
    op.execute("UPDATE disruptions SET created_at = detected_at WHERE created_at IS NULL")


def downgrade() -> None:
    with op.batch_alter_table("disruptions") as batch:
        batch.drop_column("created_at")
        batch.drop_column("stacked")
