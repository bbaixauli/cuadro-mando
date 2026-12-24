"""destacados de la página de inicio

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-24 22:33:46.174133
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "home_featured",
        sa.Column("object_type", sa.String(length=30), nullable=False),
        sa.Column("object_id", sa.BigInteger(), nullable=False),
        sa.Column("role_id", sa.BigInteger(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["app_role.id"],
            name=op.f("fk_home_featured_role_i_e9c0dc"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_home_featured")),
    )
    op.create_index(
        op.f("ix_home_featured_object_795ca4"),
        "home_featured",
        ["object_type", "object_id"],
        unique=False,
    )
    op.create_index(op.f("ix_home_featured_role_id"), "home_featured", ["role_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_home_featured_role_id"), table_name="home_featured")
    op.drop_index(op.f("ix_home_featured_object_795ca4"), table_name="home_featured")
    op.drop_table("home_featured")
