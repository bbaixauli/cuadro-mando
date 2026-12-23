"""agregacion

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-23 02:44:21.431532
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dataset_agg_rule",
        sa.Column("dataset_id", sa.BigInteger(), nullable=False),
        sa.Column("role_id", sa.BigInteger(), nullable=True),
        sa.Column("group_by", cuadro_mando.db.types.PortableJSON(), nullable=False),
        sa.Column("min_group_size", sa.Integer(), nullable=True),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["dataset.id"],
            name=op.f("fk_dataset_agg_rule_dat_6def5c"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["app_role.id"],
            name=op.f("fk_dataset_agg_rule_rol_44a7dc"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset_agg_rule")),
    )
    op.create_index(
        op.f("ix_dataset_agg_rule_dataset_id"), "dataset_agg_rule", ["dataset_id"], unique=False
    )
    op.create_index(
        op.f("ix_dataset_agg_rule_role_id"), "dataset_agg_rule", ["role_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_dataset_agg_rule_role_id"), table_name="dataset_agg_rule")
    op.drop_index(op.f("ix_dataset_agg_rule_dataset_id"), table_name="dataset_agg_rule")
    op.drop_table("dataset_agg_rule")
