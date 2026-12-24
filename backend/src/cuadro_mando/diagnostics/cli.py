"""``cuadro-mando-diag``: estado del sistema desde la línea de comandos.

Sirve cuando no se puede usar la página de estado: la aplicación no arranca, no se puede iniciar
sesión (p. ej. con LDAP) o no hay navegador en el servidor::

    docker compose run --rm api cuadro-mando-diag
    docker compose run --rm api cuadro-mando-diag --only ldap --ldap-user ana --ask-password
    docker compose run --rm api cuadro-mando-diag --json

Códigos de salida: 0 todo correcto (aunque haya avisos), 1 algún apartado falla, 2 la
configuración no es válida (la aplicación no arrancaría).
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any, TextIO

import redis
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from cuadro_mando.config import Settings
from cuadro_mando.crypto import SecretBox
from cuadro_mando.db.engine import engine_from_settings
from cuadro_mando.diagnostics import Step, StepStatus
from cuadro_mando.diagnostics.catalog import catalog_markdown
from cuadro_mando.diagnostics.config import ConfigIssue, Level, config_issues
from cuadro_mando.diagnostics.ldap import diagnose_ldap
from cuadro_mando.diagnostics.system import (
    SOURCES,
    TARGETS,
    Group,
    Section,
    SystemDeps,
    diagnose_system,
)
from cuadro_mando.runtime_settings import Stored, effective
from cuadro_mando.runtime_settings import load as load_stored

SECTIONS = [
    "database",
    "storage",
    "secrets",
    "settings",
    "redis",
    "processes",
    "ldap",
    "llm",
    SOURCES,
    TARGETS,
]
SYMBOLS = {
    StepStatus.OK: "✔",
    StepStatus.WARNING: "⚠",
    StepStatus.FAILED: "✖",
    StepStatus.SKIPPED: "-",
}
COLORS = {
    StepStatus.OK: "32",
    StepStatus.WARNING: "33",
    StepStatus.FAILED: "31",
    StepStatus.SKIPPED: "2",
}
GROUP_TITLES = {
    Group.APP: "Aplicación",
    Group.INTEGRATIONS: "Integraciones",
    Group.SOURCES: "Fuentes de datos",
    Group.TARGETS: "Destinos de los envíos",
}


class _Printer:
    def __init__(self, out: TextIO, *, color: bool, verbose: bool) -> None:
        self.out = out
        self.color = color
        self.verbose = verbose

    def _paint(self, status: StepStatus, text: str) -> str:
        return f"\033[{COLORS[status]}m{text}\033[0m" if self.color else text

    def line(self, text: str = "") -> None:
        print(text, file=self.out)

    def issues(self, issues: list[ConfigIssue]) -> None:
        if not issues:
            return
        self.line("Configuración")
        for issue in issues:
            status = StepStatus.FAILED if issue.level == Level.ERROR else StepStatus.WARNING
            self.line(f"  {self._paint(status, SYMBOLS[status])} [{issue.area}] {issue.message}")
            if issue.hint:
                self.line(f"      → {issue.hint}")
        self.line()

    def section(self, section: Section) -> None:
        status = section.status
        detail = section.disabled or f"{section.duration_ms} ms"
        self.line(
            f"  {self._paint(status, SYMBOLS[status])} {section.title} "
            f"{self._paint(StepStatus.SKIPPED, f'({detail})')}"
        )
        if self.verbose or status in {StepStatus.FAILED, StepStatus.WARNING}:
            for step in section.steps:
                self.step(step)

    def step(self, step: Step) -> None:
        if not self.verbose and step.status == StepStatus.SKIPPED:
            return
        code = f" [{step.code}]" if step.code else ""
        message = f": {step.message}" if step.message else ""
        self.line(
            f"      {self._paint(step.status, SYMBOLS[step.status])} {step.title}{code}{message}"
        )
        if step.hint and step.status in {StepStatus.FAILED, StepStatus.WARNING}:
            self.line(f"          → {step.hint}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cuadro-mando-diag",
        description="Comprueba la configuración y las integraciones de cuadro-mando.",
    )
    parser.add_argument(
        "--only",
        nargs="+",
        choices=SECTIONS,
        metavar="APARTADO",
        help=f"Solo estos apartados: {', '.join(SECTIONS)}.",
    )
    parser.add_argument("--ldap-user", help="Usuario de LDAP que buscar (DN, grupos…).")
    parser.add_argument(
        "--ask-password",
        action="store_true",
        help="Pide la contraseña del usuario de LDAP para comprobarla (no se muestra).",
    )
    parser.add_argument("--json", action="store_true", help="Resultado en JSON.")
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Todos los pasos, no solo los que fallan."
    )
    parser.add_argument(
        "--catalog",
        action="store_true",
        help="Muestra el catálogo de errores reconocidos (Markdown) y termina.",
    )
    return parser


def _settings_error(exc: ValidationError, out: TextIO) -> int:
    print("La configuración no es válida: la aplicación no arrancaría.", file=out)
    for error in exc.errors():
        where = "__".join(str(p) for p in error["loc"]).upper()
        print(f"  ✖ CM_{where}: {error['msg']}", file=out)
    return 2


def _as_json(sections: list[Section], issues: list[ConfigIssue], ok: bool) -> dict[str, Any]:
    return {
        "ok": ok,
        "config": [asdict(i) for i in issues],
        "sections": [
            {
                "key": s.key,
                "title": s.title,
                "group": s.group,
                "status": s.status,
                "disabled": s.disabled,
                "steps": [asdict(step) for step in s.steps],
            }
            for s in sections
        ],
    }


def _stored(engine: Engine) -> Stored:
    """La configuración de la administración; vacía si no se puede leer (lo dirá la BBDD)."""
    try:
        with Session(engine) as db:
            return load_stored(db)
    except Exception:
        return {}


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    out = out or sys.stdout
    args = _parser().parse_args(argv)
    if args.catalog:
        out.write(catalog_markdown())
        return 0
    try:
        settings = Settings()
    except ValidationError as exc:
        return _settings_error(exc, out)

    only = set(args.only) if args.only else None
    engine = engine_from_settings(settings.database)
    client = redis.Redis.from_url(
        settings.redis.url.get_secret_value(), socket_timeout=5, socket_connect_timeout=5
    )
    env, stored = settings, _stored(engine)
    box = SecretBox.from_settings(env.secrets)
    settings = effective(env, stored, box)
    try:
        status = diagnose_system(SystemDeps(settings, engine, client, env=env), only)
    finally:
        client.close()
        engine.dispose()
    sections = status.sections
    if args.ldap_user:
        password = (
            getpass.getpass(f"Contraseña de {args.ldap_user}: ") if args.ask_password else None
        )
        user_steps = diagnose_ldap(settings.ldap, args.ldap_user, password).diagnosis.steps
        user_section = Section("ldap", f"LDAP ({args.ldap_user})", Group.INTEGRATIONS, user_steps)
        sections = [s for s in sections if s.key != "ldap"] + [user_section]
    issues = config_issues(settings, env=env, stored=stored, box=box)
    ok = all(s.ok for s in sections)

    if args.json:
        json.dump(_as_json(sections, issues, ok), out, ensure_ascii=False, indent=2, default=str)
        out.write("\n")
        return 0 if ok else 1

    printer = _Printer(
        out, color=out.isatty() and "NO_COLOR" not in os.environ, verbose=args.verbose
    )
    printer.issues(issues)
    for group in Group:
        in_group = [s for s in sections if s.group == group]
        if not in_group:
            continue
        printer.line(GROUP_TITLES[group])
        for section in in_group:
            printer.section(section)
        printer.line()
    failed = [s.title for s in sections if not s.ok]
    printer.line(f"Con errores: {', '.join(failed)}." if failed else "Todo correcto.")
    return 0 if ok else 1


def run() -> None:
    sys.exit(main())
