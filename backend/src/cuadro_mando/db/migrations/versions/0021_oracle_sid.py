"""servidores Oracle: conexión por SID además de por nombre de servicio

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-23 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "db_server",
        sa.Column("use_sid", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("db_server", "use_sid")
