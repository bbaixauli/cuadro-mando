"""consultas

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-23 00:47:40.572854
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "saved_query",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("connection_id", sa.BigInteger(), nullable=False),
        sa.Column("sql_text", sa.Text(), nullable=False),
        sa.Column("parameters", cuadro_mando.db.types.PortableJSON(), nullable=False),
        sa.Column("columns", cuadro_mando.db.types.PortableJSON(), nullable=False),
        sa.Column("owner_id", sa.BigInteger(), nullable=True),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id"], ["db_connection.id"], name=op.f("fk_saved_query_connecti_165597")
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["app_user.id"],
            name=op.f("fk_saved_query_owner_id_36a82c"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_saved_query")),
        sa.UniqueConstraint("name", name=op.f("uq_saved_query_name")),
    )
    op.create_index(
        op.f("ix_saved_query_connection_id"), "saved_query", ["connection_id"], unique=False
    )
    op.create_index(op.f("ix_saved_query_owner_id"), "saved_query", ["owner_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_saved_query_owner_id"), table_name="saved_query")
    op.drop_index(op.f("ix_saved_query_connection_id"), table_name="saved_query")
    op.drop_table("saved_query")
