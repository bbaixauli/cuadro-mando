"""Reglas de nombres de identificadores portables entre PostgreSQL y Oracle.

- Máximo 30 caracteres: Oracle con ``COMPATIBLE`` < 12.2 (habitual en BBDD migradas) no admite más.
- Minúsculas, sin comillas y sin palabras reservadas de Oracle ni de PostgreSQL.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from sqlalchemy import Table

MAX_IDENTIFIER_LENGTH = 30
IDENTIFIER_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


RESERVED_WORDS = _words(
    # Oracle 19c (V$RESERVED_WORDS con RESERVED = 'Y')
    """
    access add all alter and any as asc audit between by char check cluster column comment compress
    connect create current date decimal default delete desc distinct drop else exclusive exists file
    float for from grant group having identified immediate in increment index initial insert integer
    intersect into is level like lock long maxextents minus mlslabel mode modify noaudit nocompress
    not nowait null number of offline on online option or order pctfree prior public raw rename
    resource revoke row rowid rownum rows select session set share size smallint start successful
    synonym sysdate table then to trigger uid union unique update user validate values varchar
    varchar2 view whenever where with
    """
    # PostgreSQL (reservadas en SQL:2016 y PostgreSQL)
    """
    analyse analyze array asymmetric both case cast collate constraint current_catalog current_date
    current_role current_time current_timestamp current_user do end except false fetch foreign
    leading limit localtime localtimestamp offset only placing primary references returning
    session_user some symmetric trailing true using variadic window
    """
)


def shorten(name: str, max_length: int = MAX_IDENTIFIER_LENGTH) -> str:
    """Acorta ``name`` de forma determinista añadiendo un hash si supera ``max_length``."""
    if len(name) <= max_length:
        return name
    digest = hashlib.sha1(name.encode(), usedforsecurity=False).hexdigest()[:6]
    return f"{name[: max_length - 7].rstrip('_')}_{digest}"


def _columns(constraint: Any) -> str:
    return "_".join(c.name for c in constraint.columns)


def _ix(constraint: Any, table: Table) -> str:
    return shorten(f"ix_{table.name}_{_columns(constraint)}")


def _uq(constraint: Any, table: Table) -> str:
    return shorten(f"uq_{table.name}_{_columns(constraint)}")


def _ck(constraint: Any, table: Table) -> str:
    return shorten(f"ck_{table.name}_{constraint.name}")


def _fk(constraint: Any, table: Table) -> str:
    referred = constraint.elements[0].column.table.name
    return shorten(f"fk_{table.name}_{_columns(constraint)}_{referred}")


def _pk(_constraint: Any, table: Table) -> str:
    return shorten(f"pk_{table.name}")


NAMING_CONVENTION: dict[str, Any] = {
    "cm_ix": _ix,
    "cm_uq": _uq,
    "cm_ck": _ck,
    "cm_fk": _fk,
    "cm_pk": _pk,
    "ix": "%(cm_ix)s",
    "uq": "%(cm_uq)s",
    "ck": "%(cm_ck)s",
    "fk": "%(cm_fk)s",
    "pk": "%(cm_pk)s",
}


def identifier_problems(name: str) -> list[str]:
    """Devuelve los incumplimientos de las reglas de nombres para ``name`` (vacío si es válido)."""
    problems = []
    if len(name) > MAX_IDENTIFIER_LENGTH:
        problems.append(f"más de {MAX_IDENTIFIER_LENGTH} caracteres")
    if not IDENTIFIER_RE.match(name):
        problems.append("debe ser minúsculas, dígitos y '_' empezando por letra")
    if name in RESERVED_WORDS:
        problems.append("palabra reservada")
    return problems
