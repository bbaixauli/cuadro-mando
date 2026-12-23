"""ldap

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-22 22:53:03.705039
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "role_ldap_group",
        sa.Column("role_id", sa.BigInteger(), nullable=False),
        sa.Column("group_name", sa.String(length=500), nullable=False),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["app_role.id"],
            name=op.f("fk_role_ldap_group_role_05d6b9"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("role_id", "group_name", name=op.f("pk_role_ldap_group")),
    )
    op.add_column("app_user", sa.Column("external_dn", sa.String(length=1000), nullable=True))
    op.add_column(
        "app_user", sa.Column("attributes", cuadro_mando.db.types.PortableJSON(), nullable=True)
    )
    op.add_column(
        "app_user", sa.Column("synced_at", cuadro_mando.db.types.UTCDateTime(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("app_user", "synced_at")
    op.drop_column("app_user", "attributes")
    op.drop_column("app_user", "external_dn")
    op.drop_table("role_ldap_group")
