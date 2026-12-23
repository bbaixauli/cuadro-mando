"""limites de conexion

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-23 00:12:40.961446
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("db_connection", sa.Column("max_concurrency", sa.Integer(), nullable=True))
    op.add_column("db_connection", sa.Column("query_timeout_seconds", sa.Integer(), nullable=True))
    op.add_column("db_connection", sa.Column("max_rows", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("db_connection", "max_rows")
    op.drop_column("db_connection", "query_timeout_seconds")
    op.drop_column("db_connection", "max_concurrency")
