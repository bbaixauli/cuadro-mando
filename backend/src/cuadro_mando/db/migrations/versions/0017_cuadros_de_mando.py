"""cuadros de mando

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-23 04:14:03.842918
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dashboard",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("spec", cuadro_mando.db.types.PortableJSON(), nullable=False),
        sa.Column("published_spec", cuadro_mando.db.types.PortableJSON(), nullable=True),
        sa.Column("published_at", cuadro_mando.db.types.UTCDateTime(), nullable=True),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("owner_id", sa.BigInteger(), nullable=True),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["app_user.id"],
            name=op.f("fk_dashboard_owner_id_app_user"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dashboard")),
        sa.UniqueConstraint("name", name=op.f("uq_dashboard_name")),
    )
    op.create_index(op.f("ix_dashboard_owner_id"), "dashboard", ["owner_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_dashboard_owner_id"), table_name="dashboard")
    op.drop_table("dashboard")
