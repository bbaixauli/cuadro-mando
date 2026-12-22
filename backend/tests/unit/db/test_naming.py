from typing import cast

import pytest
from sqlalchemy import ForeignKey, Index, String, Table, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from cuadro_mando.db.base import Base, IdMixin
from cuadro_mando.db.models import Base as ModelsBase
from cuadro_mando.db.naming import MAX_IDENTIFIER_LENGTH, identifier_problems, shorten


def _all_identifiers() -> list[tuple[str, str]]:
    """(descripción, nombre) de tablas, columnas, restricciones e índices de los modelos."""
    names: list[tuple[str, str]] = []
    for table in ModelsBase.metadata.tables.values():
        names.append(("tabla", table.name))
        names.extend((f"columna {table.name}", c.name) for c in table.columns)
        names.extend(
            (f"restricción {table.name}", str(c.name)) for c in table.constraints if c.name
        )
        names.extend((f"índice {table.name}", str(i.name)) for i in table.indexes if i.name)
    return names


@pytest.mark.parametrize(("kind", "name"), _all_identifiers())
def test_identificadores_de_los_modelos_son_portables(kind: str, name: str) -> None:
    assert identifier_problems(name) == [], f"{kind}: {name!r}"


def test_shorten_no_cambia_nombres_cortos() -> None:
    assert shorten("ix_tabla_col") == "ix_tabla_col"


def test_shorten_es_determinista_y_respeta_el_maximo() -> None:
    largo = "ix_dashboard_component_filter_dataset_column_id"
    corto = shorten(largo)

    assert len(corto) <= MAX_IDENTIFIER_LENGTH
    assert corto == shorten(largo)
    assert corto != shorten(largo + "_x")


def test_identifier_problems_detecta_incumplimientos() -> None:
    assert identifier_problems("user")
    assert identifier_problems("MiTabla")
    assert identifier_problems("a" * 31)
    assert identifier_problems("tabla_valida") == []


def test_convencion_acorta_nombres_de_restricciones_largos() -> None:
    class Padre(IdMixin, Base):
        __tablename__ = "tabla_padre_con_nombre_largo"

    class Hija(IdMixin, Base):
        __tablename__ = "tabla_hija_con_nombre_largo"
        __table_args__ = (
            UniqueConstraint("codigo_de_negocio", "padre_con_nombre_id"),
            Index(None, "codigo_de_negocio"),
        )
        codigo_de_negocio: Mapped[str] = mapped_column(String(50))
        padre_con_nombre_id: Mapped[int] = mapped_column(ForeignKey(Padre.id))

    try:
        table = cast(Table, Hija.__table__)
        names = [str(c.name) for c in table.constraints] + [str(i.name) for i in table.indexes]
        assert names
        assert all(len(n) <= MAX_IDENTIFIER_LENGTH for n in names), names
    finally:
        Base.metadata.remove(cast(Table, Hija.__table__))
        Base.metadata.remove(cast(Table, Padre.__table__))
