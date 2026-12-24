"""favoritos de los usuarios (cuadros, consultas, tablas y datos combinados)

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-24 21:52:46.325731
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_favorite",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("object_type", sa.String(length=30), nullable=False),
        sa.Column("object_id", sa.BigInteger(), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["app_user.id"],
            name=op.f("fk_user_favorite_user_i_e661ab"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "user_id", "object_type", "object_id", name=op.f("pk_user_favorite")
        ),
    )
    op.create_index(
        op.f("ix_user_favorite_object_369f5b"),
        "user_favorite",
        ["object_type", "object_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_user_favorite_object_369f5b"), table_name="user_favorite")
    op.drop_table("user_favorite")
