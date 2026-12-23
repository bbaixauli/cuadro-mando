"""política de datos del LLM: el envío por dataset puede quedar sin decidir

Hasta ahora ``llm_allowed`` valía ``false`` por defecto; ese valor pasa a ``NULL`` (sin decidir,
vale lo que diga ``CM_LLM__DATA_POLICY``). Los datasets ya permitidos se mantienen.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-23 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Se recrea la columna en lugar de modificarla: en Oracle un valor por defecto no se puede quitar
# (``DEFAULT NULL`` queda guardado como texto y no coincide con el modelo).


def _replace(server_default: sa.TextClause | sa.sql.elements.False_ | None) -> None:
    """Nueva columna (con el valor por defecto indicado) que solo conserva los ``true``."""
    op.add_column(
        "dataset",
        sa.Column("llm_allowed_new", sa.Boolean(), server_default=server_default, nullable=True),
    )
    op.execute(
        sa.text("UPDATE dataset SET llm_allowed_new = :yes WHERE llm_allowed = :yes").bindparams(
            yes=True
        )
    )
    op.drop_column("dataset", "llm_allowed")
    op.alter_column("dataset", "llm_allowed_new", new_column_name="llm_allowed")


def upgrade() -> None:
    # Los permitidos se mantienen; los que estaban en ``false`` por defecto quedan sin decidir.
    _replace(None)


def downgrade() -> None:
    _replace(sa.false())
    op.alter_column("dataset", "llm_allowed", existing_type=sa.Boolean(), nullable=False)
