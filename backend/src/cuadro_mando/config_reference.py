"""Referencia de las variables de configuración, generada desde los modelos de ``config.py``.

``docs/configuracion.md`` tiene una parte escrita a mano (introducción y ejemplos) y otra generada
entre dos marcas, que se regenera con::

    uv run python -m cuadro_mando.config_reference ../docs/configuracion.md

(o ``make docs-config`` desde la raíz). Una prueba unitaria falla si no está al día.
"""

from __future__ import annotations

import inspect
import json
import sys
import types
from enum import Enum
from pathlib import Path
from typing import Any, Union, get_args, get_origin

import annotated_types
from pydantic import BaseModel, SecretStr
from pydantic.fields import FieldInfo
from pydantic_core import PydanticUndefined

from cuadro_mando.config import Settings
from cuadro_mando.runtime_settings import EDITABLE

ADMIN_NOTE = (
    "Las marcadas con «sí» en *Administración* se gestionan en *Administración → Configuración*: "
    "la variable solo da el valor inicial, que se copia a la BBDD en el primer arranque (ver "
    "[Configuración desde la administración](#configuración-desde-la-administración))."
)

START = "<!-- inicio:referencia (generado: no editar a mano) -->"
END = "<!-- fin:referencia -->"

PREFIX = "CM_"
DELIMITER = "__"

#: Título de cada sección (los campos de ``Settings`` que son modelos), en el orden del documento.
SECTIONS: dict[str, str] = {
    "database": "BBDD interna",
    "redis": "Redis",
    "api": "API",
    "auth": "Autenticación y sesiones",
    "ldap": "LDAP / Active Directory",
    "secrets": "Secretos",
    "connections": "Conexiones a las fuentes de datos",
    "storage": "Almacenamiento de los datasets",
    "datasets": "Datasets y descargas",
    "tables": "Tablas internas",
    "worker": "Planificador y workers",
    "audit": "Auditoría",
    "llm": "LLM",
    "mail": "Correo",
}

#: Variables que solo usa docker compose (no la aplicación).
COMPOSE_VARIABLES: dict[str, str] = {
    "CM_ENV_FILE": "Fichero con las variables `CM_*` que se pasan al backend (por defecto `.env`).",
    "HTTP_PROXY": "Proxy HTTP para construir las imágenes y para las salidas del backend.",
    "HTTPS_PROXY": "Proxy HTTPS, como `HTTP_PROXY`.",
    "NO_PROXY": "Destinos sin proxy; los servicios internos del compose se añaden siempre.",
    "CA_DIR": "Carpeta (relativa a la raíz del repositorio) con CAs en PEM que se instalan en las "
    "imágenes al construirlas.",
    "CERTS_DIR": "Carpeta del host con CAs en PEM que se monta en `/certs` del backend al "
    "ejecutar.",
    "HTTP_PORT": "Puerto (o `ip:puerto`) publicado de la web; por defecto `8080`.",
    "API_PORT": "Puerto publicado de la API; por defecto `127.0.0.1:8000` (solo local).",
    "IMAGE_PREFIX": "Prefijo de las imágenes de la aplicación (p. ej. un registro interno).",
    "TAG": "Etiqueta de las imágenes de la aplicación; por defecto `dev`.",
    "POSTGRES_IMAGE": "Imagen de PostgreSQL (para usar un registro interno o un espejo).",
    "REDIS_IMAGE": "Imagen de Redis.",
    "ORACLE_IMAGE": "Imagen de Oracle (con `compose.oracle.yaml`).",
}


#: Variables que leen los puntos de entrada de las imágenes (no la aplicación).
IMAGE_VARIABLES: dict[str, str] = {
    "CM_MIGRATE_ON_START": "Backend: con `true`, la orden `api` aplica las migraciones antes de "
    "arrancar (útil sin un servicio `migrate` aparte, p. ej. en Kubernetes con una réplica).",
    "CM_EXTRA_CA_DIR": "Backend: carpeta con CAs en PEM que se añaden a las del sistema al "
    "arrancar; por defecto `/certs`.",
    "API_UPSTREAM": "Frontend: URL de la API a la que nginx reenvía `/api` y `/health`; por "
    "defecto `http://api:8000`. En Kubernetes, el nombre completo del servicio.",
}


def _env(prefix: str, name: str) -> str:
    return f"{prefix}{name.upper()}"


def _strip_optional(annotation: Any) -> tuple[Any, bool]:
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        args = [a for a in get_args(annotation) if a is not type(None)]
        if len(args) == 1:
            return args[0], True
    return annotation, False


def _bounds(field: FieldInfo) -> str:
    low = high = None
    for item in field.metadata:
        if isinstance(item, annotated_types.Ge):
            low = f"≥ {item.ge}"
        elif isinstance(item, annotated_types.Gt):
            low = f"> {item.gt}"
        elif isinstance(item, annotated_types.Le):
            high = f"≤ {item.le}"
    if low and high:
        return f", {low} y {high}"
    return f", {low or high}" if low or high else ""


def _type(field: FieldInfo) -> str:
    annotation, _ = _strip_optional(field.annotation)
    origin = get_origin(annotation)
    if inspect.isclass(annotation) and issubclass(annotation, Enum):
        return " · ".join(f"`{m.value}`" for m in annotation)
    if origin is list:
        (item,) = get_args(annotation)
        return "lista de secretos, por comas" if item is SecretStr else "lista, por comas"
    if origin is tuple:
        return "lista JSON de enteros"
    names = {
        bool: "`true` · `false`",
        int: "entero",
        float: "número",
        str: "texto",
        SecretStr: "secreto",
        Path: "ruta",
    }
    return names[annotation] + _bounds(field)


def _default(field: FieldInfo) -> str:
    if field.default_factory is not None:
        value: Any = field.default_factory()  # type: ignore[call-arg]
    elif field.default is PydanticUndefined:
        return "obligatorio"
    else:
        value = field.default
    if isinstance(value, SecretStr):
        value = value.get_secret_value()
    if value is None or value == []:
        return "—"
    if isinstance(value, Enum):
        value = value.value
    if isinstance(value, bool):
        value = str(value).lower()
    if isinstance(value, tuple):
        value = json.dumps(list(value))
    if value == "":
        return "vacío"
    return f"`{value}`"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _doc(model: type[BaseModel]) -> str:
    """Docstring del modelo, con ``literal`` de RST pasado a Markdown."""
    doc = inspect.cleandoc(model.__doc__) if "__doc__" in vars(model) and model.__doc__ else ""
    return doc.replace("``", "`")


def _table(
    model: type[BaseModel], prefix: str, editable: tuple[str, ...] | None = None
) -> list[str]:
    """Tabla de variables; con ``editable``, la columna de las que se gestionan en la pantalla."""
    if editable is None:
        lines = ["| Variable | Tipo | Por defecto | Descripción |", "| --- | --- | --- | --- |"]
    else:
        lines = [
            "| Variable | Tipo | Por defecto | Administración | Descripción |",
            "| --- | --- | --- | --- | --- |",
        ]
    for name, field in model.model_fields.items():
        if _is_section(field):
            continue
        admin = "" if editable is None else ("sí | " if name in editable else "no | ")
        lines.append(
            f"| `{_env(prefix, name)}` | {_cell(_type(field))} | {_cell(_default(field))} "
            f"| {admin}{_cell(field.description or '')} |"
        )
    return lines


def _is_section(field: FieldInfo) -> bool:
    return inspect.isclass(field.annotation) and issubclass(field.annotation, BaseModel)


def variables() -> dict[str, FieldInfo]:
    """Todas las variables ``CM_*`` de la aplicación, con su campo."""
    found: dict[str, FieldInfo] = {}
    for name, field in Settings.model_fields.items():
        if _is_section(field):
            model: type[BaseModel] = field.annotation  # type: ignore[assignment]
            prefix = _env(PREFIX, name) + DELIMITER
            found |= {_env(prefix, n): f for n, f in model.model_fields.items()}
        else:
            found[_env(PREFIX, name)] = field
    return found


def reference_markdown() -> str:
    """La parte generada de ``docs/configuracion.md`` (sin las marcas)."""
    fields = Settings.model_fields
    missing = [n for n, f in fields.items() if _is_section(f) and n not in SECTIONS]
    if missing:
        raise ValueError(f"Faltan títulos en SECTIONS para: {', '.join(missing)}")
    out = ["## General", "", *_table(Settings, PREFIX), ""]
    for name, title in SECTIONS.items():
        model: type[BaseModel] = fields[name].annotation  # type: ignore[assignment]
        prefix = _env(PREFIX, name) + DELIMITER
        out += [f"## {title}", "", f"Variables `{prefix}*`.", ""]
        doc = _doc(model)
        if doc and doc.rstrip(".") != title:
            out += [doc, ""]
        editable = EDITABLE.get(name)
        if editable:
            out += [ADMIN_NOTE, ""]
        out += [*_table(model, prefix, editable), ""]
    out += [
        "## Variables de las imágenes",
        "",
        "Las leen los puntos de entrada de los contenedores al arrancar, no la aplicación.",
        "",
        "| Variable | Descripción |",
        "| --- | --- |",
        *(f"| `{name}` | {_cell(text)} |" for name, text in IMAGE_VARIABLES.items()),
        "",
        "## Variables de docker compose",
        "",
        "No las lee la aplicación: las usa `compose.yaml` al construir y arrancar los servicios.",
        "",
        "| Variable | Descripción |",
        "| --- | --- |",
        *(f"| `{name}` | {_cell(text)} |" for name, text in COMPOSE_VARIABLES.items()),
    ]
    return "\n".join(out).rstrip() + "\n"


def render(document: str) -> str:
    """``document`` con la parte generada al día."""
    head, sep, rest = document.partition(START)
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise ValueError(f"El documento debe tener las marcas {START!r} y {END!r}")
    return f"{head}{START}\n\n{reference_markdown()}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        sys.stderr.write("Uso: python -m cuadro_mando.config_reference docs/configuracion.md\n")
        return 2
    path = Path(args[0])
    path.write_text(render(path.read_text(encoding="utf-8")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
