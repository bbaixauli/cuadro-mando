"""análisis con LLM: envío permitido y columnas enmascaradas por dataset

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-23 07:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "dataset",
        sa.Column("llm_allowed", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "dataset",
        sa.Column("llm_masked_columns", cuadro_mando.db.types.PortableJSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("dataset", "llm_masked_columns")
    op.drop_column("dataset", "llm_allowed")
