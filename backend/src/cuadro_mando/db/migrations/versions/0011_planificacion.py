"""planificacion

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-23 01:32:37.666940
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "query_schedule",
        sa.Column("query_id", sa.BigInteger(), nullable=False),
        sa.Column("cron", sa.String(length=100), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("param_values", cuadro_mando.db.types.PortableJSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("max_retries", sa.Integer(), nullable=False),
        sa.Column("last_enqueued_at", cuadro_mando.db.types.UTCDateTime(), nullable=True),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["query_id"],
            ["saved_query.id"],
            name=op.f("fk_query_schedule_query_e66811"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_query_schedule")),
        sa.UniqueConstraint("query_id", name=op.f("uq_query_schedule_query_id")),
    )
    op.add_column(
        "dataset_snapshot",
        sa.Column("attempt", sa.Integer(), nullable=False, server_default=sa.text("1")),
    )


def downgrade() -> None:
    op.drop_column("dataset_snapshot", "attempt")
    op.drop_table("query_schedule")
