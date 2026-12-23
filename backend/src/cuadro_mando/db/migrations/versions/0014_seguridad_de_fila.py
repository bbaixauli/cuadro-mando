"""seguridad de fila

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-23 02:29:13.887154
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dataset_row_exempt",
        sa.Column("dataset_id", sa.BigInteger(), nullable=False),
        sa.Column("role_id", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["dataset.id"],
            name=op.f("fk_dataset_row_exempt_d_3176c1"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["app_role.id"],
            name=op.f("fk_dataset_row_exempt_r_ed808f"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("dataset_id", "role_id", name=op.f("pk_dataset_row_exempt")),
    )
    op.create_index(
        op.f("ix_dataset_row_exempt_role_id"), "dataset_row_exempt", ["role_id"], unique=False
    )
    op.create_table(
        "dataset_row_rule",
        sa.Column("dataset_id", sa.BigInteger(), nullable=False),
        sa.Column("role_id", sa.BigInteger(), nullable=True),
        sa.Column("column_name", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("attribute", sa.String(length=100), nullable=True),
        sa.Column("fixed_values", cuadro_mando.db.types.PortableJSON(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["dataset.id"],
            name=op.f("fk_dataset_row_rule_dat_195315"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["app_role.id"],
            name=op.f("fk_dataset_row_rule_rol_31df53"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset_row_rule")),
    )
    op.create_index(
        op.f("ix_dataset_row_rule_dataset_id"), "dataset_row_rule", ["dataset_id"], unique=False
    )
    op.create_index(
        op.f("ix_dataset_row_rule_role_id"), "dataset_row_rule", ["role_id"], unique=False
    )
    op.add_column(
        "dataset",
        sa.Column("row_security", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "dataset_export", sa.Column("policy", cuadro_mando.db.types.PortableJSON(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("dataset_export", "policy")
    op.drop_column("dataset", "row_security")
    op.drop_index(op.f("ix_dataset_row_rule_role_id"), table_name="dataset_row_rule")
    op.drop_index(op.f("ix_dataset_row_rule_dataset_id"), table_name="dataset_row_rule")
    op.drop_table("dataset_row_rule")
    op.drop_index(op.f("ix_dataset_row_exempt_role_id"), table_name="dataset_row_exempt")
    op.drop_table("dataset_row_exempt")
