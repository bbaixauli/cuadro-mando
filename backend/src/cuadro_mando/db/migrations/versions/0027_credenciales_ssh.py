"""credenciales con clave SSH: tipo y clave privada cifrada

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-24 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Sin valor por defecto en la columna (Oracle lo refleja con espacios y autogenerate vería
    # una diferencia): se rellenan las filas que hay y después se exige.
    op.add_column("db_credential", sa.Column("kind", sa.String(length=16), nullable=True))
    op.execute("UPDATE db_credential SET kind = 'password'")
    op.alter_column("db_credential", "kind", existing_type=sa.String(length=16), nullable=False)
    op.add_column("db_credential", sa.Column("private_key_encrypted", sa.Text(), nullable=True))


def downgrade() -> None:
    # Las credenciales con clave SSH pierden la clave: quedan como usuario y frase de paso.
    op.drop_column("db_credential", "private_key_encrypted")
    op.drop_column("db_credential", "kind")
