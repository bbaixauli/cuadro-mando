"""envíos de resultados: destinos, envíos por consulta y su historial

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-24 14:29:26.953996
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "delivery_target",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("address", sa.String(length=2000), nullable=False),
        sa.Column("credential_id", sa.BigInteger(), nullable=True),
        sa.Column("options", cuadro_mando.db.types.PortableJSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["credential_id"], ["db_credential.id"], name=op.f("fk_delivery_target_cred_29f8a5")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_delivery_target")),
        sa.UniqueConstraint("name", name=op.f("uq_delivery_target_name")),
    )
    op.create_index(
        op.f("ix_delivery_target_cred_53d1dc"), "delivery_target", ["credential_id"], unique=False
    )
    op.create_table(
        "query_delivery",
        sa.Column("query_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("target_id", sa.BigInteger(), nullable=True),
        sa.Column("export_format", sa.String(length=8), nullable=False),
        sa.Column("file_name", sa.String(length=300), nullable=True),
        sa.Column("options", cuadro_mando.db.types.PortableJSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("skip_empty", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=100), nullable=True),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["query_id"],
            ["saved_query.id"],
            name=op.f("fk_query_delivery_query_154f07"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["target_id"], ["delivery_target.id"], name=op.f("fk_query_delivery_targe_467ef6")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_query_delivery")),
    )
    op.create_index(
        op.f("ix_query_delivery_query_id"), "query_delivery", ["query_id"], unique=False
    )
    op.create_index(
        op.f("ix_query_delivery_target_id"), "query_delivery", ["target_id"], unique=False
    )
    op.create_table(
        "delivery_run",
        sa.Column("delivery_id", sa.BigInteger(), nullable=False),
        sa.Column("snapshot_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("started_at", cuadro_mando.db.types.UTCDateTime(), nullable=True),
        sa.Column("finished_at", cuadro_mando.db.types.UTCDateTime(), nullable=True),
        sa.Column("file_name", sa.String(length=300), nullable=True),
        sa.Column("row_count", sa.BigInteger(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("truncated", sa.Boolean(), nullable=False),
        sa.Column("error", sa.String(length=2000), nullable=True),
        sa.Column("detail", cuadro_mando.db.types.PortableJSON(), nullable=True),
        sa.Column("triggered_by", sa.String(length=100), nullable=True),
        sa.Column("link_hash", sa.String(length=64), nullable=True),
        sa.Column("link_path", sa.String(length=500), nullable=True),
        sa.Column("link_expires_at", cuadro_mando.db.types.UTCDateTime(), nullable=True),
        sa.Column("link_downloads", sa.Integer(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.ForeignKeyConstraint(
            ["delivery_id"],
            ["query_delivery.id"],
            name=op.f("fk_delivery_run_deliver_1f7ac2"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_delivery_run")),
        sa.UniqueConstraint("link_hash", name=op.f("uq_delivery_run_link_hash")),
    )
    op.create_index(
        op.f("ix_delivery_run_deliver_e7bf48"),
        "delivery_run",
        ["delivery_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_delivery_run_deliver_e7bf48"), table_name="delivery_run")
    op.drop_table("delivery_run")
    op.drop_index(op.f("ix_query_delivery_target_id"), table_name="query_delivery")
    op.drop_index(op.f("ix_query_delivery_query_id"), table_name="query_delivery")
    op.drop_table("query_delivery")
    op.drop_index(op.f("ix_delivery_target_cred_53d1dc"), table_name="delivery_target")
    op.drop_table("delivery_target")
