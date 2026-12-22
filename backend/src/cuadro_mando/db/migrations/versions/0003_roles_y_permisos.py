"""roles y permisos

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-22 22:27:38.249074
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_role",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_role")),
        sa.UniqueConstraint("name", name=op.f("uq_app_role_name")),
    )
    op.create_table(
        "object_grant",
        sa.Column("role_id", sa.BigInteger(), nullable=False),
        sa.Column("object_type", sa.String(length=30), nullable=False),
        sa.Column("object_id", sa.BigInteger(), nullable=False),
        sa.Column("permission", sa.String(length=20), nullable=False),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["app_role.id"],
            name=op.f("fk_object_grant_role_id_42b3a0"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "role_id", "object_type", "object_id", "permission", name=op.f("pk_object_grant")
        ),
    )
    op.create_index(
        op.f("ix_object_grant_object_9180ca"),
        "object_grant",
        ["object_type", "object_id"],
        unique=False,
    )
    op.create_table(
        "role_permission",
        sa.Column("role_id", sa.BigInteger(), nullable=False),
        sa.Column("permission", sa.String(length=50), nullable=False),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["app_role.id"],
            name=op.f("fk_role_permission_role_504a2a"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("role_id", "permission", name=op.f("pk_role_permission")),
    )
    op.create_table(
        "user_role",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("role_id", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["app_role.id"],
            name=op.f("fk_user_role_role_id_app_role"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["app_user.id"],
            name=op.f("fk_user_role_user_id_app_user"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "role_id", name=op.f("pk_user_role")),
    )
    op.create_index(op.f("ix_user_role_role_id"), "user_role", ["role_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_user_role_role_id"), table_name="user_role")
    op.drop_table("user_role")
    op.drop_table("role_permission")
    op.drop_index(op.f("ix_object_grant_object_9180ca"), table_name="object_grant")
    op.drop_table("object_grant")
    op.drop_table("app_role")
