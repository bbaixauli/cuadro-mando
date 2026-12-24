"""datasets combinados: cruces de otros datasets (definición, descripción y propietario)

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-24 00:56:07.155397
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("dataset", sa.Column("description", sa.String(length=1000), nullable=True))
    op.add_column(
        "dataset", sa.Column("definition", cuadro_mando.db.types.PortableJSON(), nullable=True)
    )
    op.add_column("dataset", sa.Column("owner_id", sa.BigInteger(), nullable=True))
    op.create_index(op.f("ix_dataset_owner_id"), "dataset", ["owner_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_dataset_owner_id_app_user"),
        "dataset",
        "app_user",
        ["owner_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_dataset_owner_id_app_user"), "dataset", type_="foreignkey")
    op.drop_index(op.f("ix_dataset_owner_id"), table_name="dataset")
    op.drop_column("dataset", "owner_id")
    op.drop_column("dataset", "definition")
    op.drop_column("dataset", "description")
