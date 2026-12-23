"""datasets

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-23 01:15:41.120119
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dataset",
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("query_id", sa.BigInteger(), nullable=True),
        sa.Column("current_snapshot_id", sa.BigInteger(), nullable=True),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["query_id"],
            ["saved_query.id"],
            name=op.f("fk_dataset_query_id_sav_27449f"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset")),
        sa.UniqueConstraint("query_id", name=op.f("uq_dataset_query_id")),
    )
    op.create_table(
        "dataset_snapshot",
        sa.Column("dataset_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("path", sa.String(length=500), nullable=True),
        sa.Column("started_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("finished_at", cuadro_mando.db.types.UTCDateTime(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("row_count", sa.BigInteger(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("truncated", sa.Boolean(), nullable=False),
        sa.Column("sql_hash", sa.String(length=64), nullable=True),
        sa.Column("parameters", cuadro_mando.db.types.PortableJSON(), nullable=True),
        sa.Column("columns", cuadro_mando.db.types.PortableJSON(), nullable=True),
        sa.Column("trigger_type", sa.String(length=16), nullable=False),
        sa.Column("triggered_by", sa.String(length=100), nullable=True),
        sa.Column("error", sa.String(length=2000), nullable=True),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["dataset.id"],
            name=op.f("fk_dataset_snapshot_dat_87f5d0"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset_snapshot")),
    )
    op.create_index(
        op.f("ix_dataset_snapshot_dat_9a1df6"),
        "dataset_snapshot",
        ["dataset_id", "started_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_dataset_snapshot_dat_9a1df6"), table_name="dataset_snapshot")
    op.drop_table("dataset_snapshot")
    op.drop_table("dataset")
