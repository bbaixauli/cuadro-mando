"""fuentes REST: URL base y opciones del servidor; conexiones sin credencial

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-24 01:37:07.992287
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("db_connection", "credential_id", existing_type=sa.BIGINT(), nullable=True)
    op.add_column("db_server", sa.Column("base_url", sa.String(length=2000), nullable=True))
    op.add_column(
        "db_server", sa.Column("rest_options", cuadro_mando.db.types.PortableJSON(), nullable=True)
    )


def downgrade() -> None:
    # Falla si hay conexiones REST sin credencial: hay que borrarlas antes.
    op.drop_column("db_server", "rest_options")
    op.drop_column("db_server", "base_url")
    op.alter_column("db_connection", "credential_id", existing_type=sa.BIGINT(), nullable=False)
