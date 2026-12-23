"""retención de snapshots por consulta (Abuelo-Padre-Hijo); sin valor, la general

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-24 00:27:57.999851
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "saved_query", sa.Column("retention", cuadro_mando.db.types.PortableJSON(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("saved_query", "retention")
