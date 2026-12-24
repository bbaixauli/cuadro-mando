"""Migraciones de la BBDD interna (Alembic) y CLI ``cuadro-mando-db``."""

from __future__ import annotations

import argparse
import logging
from collections.abc import Sequence

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import Connection

SCRIPT_LOCATION = "cuadro_mando.db:migrations"


def alembic_config(connection: Connection | None = None, url: str | None = None) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", SCRIPT_LOCATION)
    cfg.set_main_option("path_separator", "os")
    if url:
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def upgrade(connection: Connection | None = None, revision: str = "head") -> None:
    command.upgrade(alembic_config(connection), revision)


def downgrade(connection: Connection | None = None, revision: str = "-1") -> None:
    command.downgrade(alembic_config(connection), revision)


def check(connection: Connection | None = None) -> None:
    """Falla si los modelos tienen cambios que no están en ninguna migración."""
    command.check(alembic_config(connection))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="cuadro-mando-db", description="Migraciones de la BBDD interna."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    up = sub.add_parser("upgrade", help="Aplica migraciones (por defecto hasta head).")
    up.add_argument("revision", nargs="?", default="head")
    down = sub.add_parser("downgrade", help="Revierte migraciones.")
    down.add_argument("revision")
    sub.add_parser("current", help="Muestra la revisión aplicada.")
    sub.add_parser("check", help="Comprueba que los modelos coinciden con las migraciones.")
    sub.add_parser("history", help="Muestra el historial de migraciones.")
    sub.add_parser(
        "rotate-secrets",
        help="Vuelve a cifrar los secretos con la clave maestra actual (tras rotarla).",
    )
    sub.add_parser("generate-key", help="Genera una clave maestra nueva (CM_SECRETS__MASTER_KEY).")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)-5s [%(name)s] %(message)s")
    logging.getLogger("alembic").setLevel(logging.INFO)

    cfg = alembic_config()
    match args.command:
        case "upgrade":
            command.upgrade(cfg, args.revision)
            if args.revision == "head":
                _seed_settings()
        case "downgrade":
            command.downgrade(cfg, args.revision)
        case "current":
            command.current(cfg, verbose=True)
        case "check":
            command.check(cfg)
        case "history":
            command.history(cfg)
        case "rotate-secrets":
            _rotate_secrets()
        case "generate-key":
            from cuadro_mando.crypto import generate_key  # noqa: PLC0415

            print(generate_key())  # noqa: T201


def _seed_settings() -> None:
    """La primera vez, copia a la BBDD la configuración editable definida en el entorno (#98)."""
    from sqlalchemy.orm import Session  # noqa: PLC0415

    from cuadro_mando import runtime_settings  # noqa: PLC0415
    from cuadro_mando.config import get_settings  # noqa: PLC0415
    from cuadro_mando.crypto import SecretBox  # noqa: PLC0415
    from cuadro_mando.db.engine import engine_from_settings  # noqa: PLC0415

    settings = get_settings()
    box = SecretBox.from_settings(settings.secrets)
    engine = engine_from_settings(settings.database)
    try:
        with Session(engine) as db, db.begin():
            result = runtime_settings.seed_and_audit(db, settings, box, username="cuadro-mando-db")
    finally:
        engine.dispose()
    for group, variables in result.copied.items():
        print(f"Configuración «{group}» copiada del entorno: {', '.join(variables)}")  # noqa: T201
    for group, variables in result.skipped.items():
        print(  # noqa: T201
            f"AVISO: la configuración «{group}» no se copia: {', '.join(variables)} necesita la "
            "clave maestra (CM_SECRETS__MASTER_KEY). Sigue saliendo del entorno."
        )


def _rotate_secrets() -> None:
    from sqlalchemy.orm import Session  # noqa: PLC0415

    from cuadro_mando import runtime_settings  # noqa: PLC0415
    from cuadro_mando.config import get_settings  # noqa: PLC0415
    from cuadro_mando.connections import rotate_secrets  # noqa: PLC0415
    from cuadro_mando.crypto import SecretBox  # noqa: PLC0415
    from cuadro_mando.db.engine import engine_from_settings  # noqa: PLC0415

    settings = get_settings()
    box = SecretBox.from_settings(settings.secrets)
    if not box.configured:
        raise SystemExit("Falta la clave maestra (CM_SECRETS__MASTER_KEY o _FILE)")
    engine = engine_from_settings(settings.database)
    try:
        with Session(engine) as db, db.begin():
            rotated = rotate_secrets(db, box) + runtime_settings.rotate(db, box)
    finally:
        engine.dispose()
    print(f"Secretos cifrados de nuevo con la clave {box.current_key_id}: {rotated}")  # noqa: T201


if __name__ == "__main__":
    main()
