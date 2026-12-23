"""tablas internas

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-23 03:14:13.680824
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "internal_table",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("columns", cuadro_mando.db.types.PortableJSON(), nullable=False),
        sa.Column("key_columns", cuadro_mando.db.types.PortableJSON(), nullable=False),
        sa.Column("owner_id", sa.BigInteger(), nullable=True),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["app_user.id"],
            name=op.f("fk_internal_table_owner_063841"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_internal_table")),
        sa.UniqueConstraint("name", name=op.f("uq_internal_table_name")),
    )
    op.create_index(
        op.f("ix_internal_table_owner_id"), "internal_table", ["owner_id"], unique=False
    )
    op.create_table(
        "internal_table_row",
        sa.Column("table_id", sa.BigInteger(), nullable=False),
        sa.Column("row_key", sa.String(length=1000), nullable=False),
        sa.Column("data", cuadro_mando.db.types.PortableJSON(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["table_id"],
            ["internal_table.id"],
            name=op.f("fk_internal_table_row_t_a12213"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_internal_table_row")),
        sa.UniqueConstraint("table_id", "row_key", name=op.f("uq_internal_table_row_t_5c1797")),
    )
    op.create_index(
        op.f("ix_internal_table_row_table_id"), "internal_table_row", ["table_id"], unique=False
    )
    op.add_column("dataset", sa.Column("table_id", sa.BigInteger(), nullable=True))
    op.create_unique_constraint(op.f("uq_dataset_table_id"), "dataset", ["table_id"])
    op.create_foreign_key(
        op.f("fk_dataset_table_id_int_b6191f"),
        "dataset",
        "internal_table",
        ["table_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.add_column("dataset_row_rule", sa.Column("table_id", sa.BigInteger(), nullable=True))
    op.add_column(
        "dataset_row_rule", sa.Column("table_match_column", sa.String(length=200), nullable=True)
    )
    op.add_column(
        "dataset_row_rule", sa.Column("table_value_column", sa.String(length=200), nullable=True)
    )
    op.create_index(
        op.f("ix_dataset_row_rule_table_id"), "dataset_row_rule", ["table_id"], unique=False
    )
    op.create_foreign_key(
        op.f("fk_dataset_row_rule_tab_8f98c7"),
        "dataset_row_rule",
        "internal_table",
        ["table_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_dataset_row_rule_tab_8f98c7"), "dataset_row_rule", type_="foreignkey"
    )
    op.drop_index(op.f("ix_dataset_row_rule_table_id"), table_name="dataset_row_rule")
    op.drop_column("dataset_row_rule", "table_value_column")
    op.drop_column("dataset_row_rule", "table_match_column")
    op.drop_column("dataset_row_rule", "table_id")
    op.drop_constraint(op.f("fk_dataset_table_id_int_b6191f"), "dataset", type_="foreignkey")
    op.drop_constraint(op.f("uq_dataset_table_id"), "dataset", type_="unique")
    op.drop_column("dataset", "table_id")
    op.drop_index(op.f("ix_internal_table_row_table_id"), table_name="internal_table_row")
    op.drop_table("internal_table_row")
    op.drop_index(op.f("ix_internal_table_owner_id"), table_name="internal_table")
    op.drop_table("internal_table")
