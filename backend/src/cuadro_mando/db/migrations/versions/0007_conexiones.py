"""conexiones

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-22 23:54:19.910069
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import cuadro_mando.db.types

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "db_credential",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("username", sa.String(length=128), nullable=False),
        sa.Column("password_encrypted", sa.String(length=1000), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_db_credential")),
        sa.UniqueConstraint("name", name=op.f("uq_db_credential_name")),
    )
    op.create_table(
        "db_server",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("engine", sa.String(length=16), nullable=False),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("database", sa.String(length=128), nullable=False),
        sa.Column("tls_mode", sa.String(length=16), nullable=False),
        sa.Column("ca_cert", sa.Text(), nullable=True),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_db_server")),
        sa.UniqueConstraint("name", name=op.f("uq_db_server_name")),
    )
    op.create_table(
        "db_connection",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("server_id", sa.BigInteger(), nullable=False),
        sa.Column("credential_id", sa.BigInteger(), nullable=False),
        sa.Column("default_schema", sa.String(length=128), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("created_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", cuadro_mando.db.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["credential_id"], ["db_credential.id"], name=op.f("fk_db_connection_creden_954a44")
        ),
        sa.ForeignKeyConstraint(
            ["server_id"], ["db_server.id"], name=op.f("fk_db_connection_server_112742")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_db_connection")),
        sa.UniqueConstraint("name", name=op.f("uq_db_connection_name")),
    )
    op.create_index(
        op.f("ix_db_connection_credential_id"), "db_connection", ["credential_id"], unique=False
    )
    op.create_index(
        op.f("ix_db_connection_server_id"), "db_connection", ["server_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_db_connection_server_id"), table_name="db_connection")
    op.drop_index(op.f("ix_db_connection_credential_id"), table_name="db_connection")
    op.drop_table("db_connection")
    op.drop_table("db_server")
    op.drop_table("db_credential")
