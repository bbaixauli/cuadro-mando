"""Política de retención Abuelo-Padre-Hijo de los snapshots."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from cuadro_mando.datasets.retention import (
    Candidate,
    RetentionPolicy,
    RetentionReason,
    retained,
)

MADRID = ZoneInfo("Europe/Madrid")
UTC = dt.UTC


def _diarios(dias: int, inicio: dt.datetime, por_dia: int = 1) -> list[Candidate]:
    """``por_dia`` snapshots diarios (cada 4 h desde las 6:00 UTC) durante ``dias`` días."""
    result: list[Candidate] = []
    for d in range(dias):
        for h in range(por_dia):
            at = inicio + dt.timedelta(days=d, hours=4 * h)
            result.append(Candidate(len(result) + 1, at))
    return result


def _fechas(candidatos: list[Candidate], ids: set[int], tz: ZoneInfo = MADRID) -> list[str]:
    por_id = {c.id: c.at.astimezone(tz) for c in candidatos}
    return sorted(por_id[i].strftime("%Y-%m-%d %H:%M") for i in ids)


def test_solo_los_ultimos_equivale_a_la_politica_anterior() -> None:
    candidatos = _diarios(10, dt.datetime(2026, 1, 1, 6, tzinfo=UTC))
    conservados = retained(candidatos, RetentionPolicy(last=3), MADRID)
    assert set(conservados) == {8, 9, 10}
    assert all(r == {RetentionReason.LAST} for r in conservados.values())


def test_diaria_conserva_el_ultimo_de_cada_dia() -> None:
    candidatos = _diarios(5, dt.datetime(2026, 3, 2, 6, tzinfo=UTC), por_dia=3)
    conservados = retained(candidatos, RetentionPolicy(last=1, daily=3), MADRID)
    # El último de cada uno de los 3 días más recientes (14:00 UTC = 15:00 en Madrid en marzo).
    assert _fechas(candidatos, set(conservados)) == [
        "2026-03-04 15:00",
        "2026-03-05 15:00",
        "2026-03-06 15:00",
    ]
    ultimo = max(c.id for c in candidatos)
    assert conservados[ultimo] == {RetentionReason.LAST, RetentionReason.DAILY}


def test_semanal_usa_semanas_iso() -> None:
    # Del jueves 1 de enero de 2026 al sábado 31: semanas ISO 1 a 5.
    candidatos = _diarios(31, dt.datetime(2026, 1, 1, 6, tzinfo=UTC))
    conservados = retained(candidatos, RetentionPolicy(last=0, weekly=3), MADRID)
    # El último de cada semana: domingos 11 y 18, y el sábado 31 (semana sin terminar).
    assert _fechas(candidatos, set(conservados)) == [
        "2026-01-18 07:00",
        "2026-01-25 07:00",
        "2026-01-31 07:00",
    ]


def test_mensual_conserva_el_ultimo_de_cada_mes() -> None:
    candidatos = _diarios(120, dt.datetime(2026, 1, 1, 6, tzinfo=UTC))
    conservados = retained(candidatos, RetentionPolicy(last=0, monthly=12), MADRID)
    assert _fechas(candidatos, set(conservados)) == [
        "2026-01-31 07:00",
        "2026-02-28 07:00",
        "2026-03-31 08:00",
        "2026-04-30 08:00",
    ]


def test_abuelo_padre_hijo_combinado() -> None:
    candidatos = _diarios(400, dt.datetime(2025, 1, 1, 6, tzinfo=UTC))
    politica = RetentionPolicy(last=3, daily=7, weekly=4, monthly=12)
    conservados = retained(candidatos, politica, MADRID)
    por_razon = {r: {i for i, rs in conservados.items() if r in rs} for r in RetentionReason}
    assert [len(por_razon[r]) for r in RetentionReason] == [3, 7, 4, 12]
    # Los diarios incluyen los últimos; el total es menor que la suma.
    assert len(conservados) < 3 + 7 + 4 + 12
    # El mensual más antiguo es el último día del mes de hace 11 meses.
    assert min(_fechas(candidatos, por_razon[RetentionReason.MONTHLY])) == "2025-03-31 08:00"


def test_los_periodos_cuentan_solo_los_que_tienen_snapshots() -> None:
    # Ejecuciones el 1 de enero, el 1 de febrero y luego nada durante meses.
    candidatos = [
        Candidate(1, dt.datetime(2026, 1, 1, 6, tzinfo=UTC)),
        Candidate(2, dt.datetime(2026, 2, 1, 6, tzinfo=UTC)),
    ]
    conservados = retained(candidatos, RetentionPolicy(last=0, daily=2), MADRID)
    assert set(conservados) == {1, 2}


def test_el_dia_depende_de_la_zona_horaria() -> None:
    # 23:30 UTC del 1 de julio ya es día 2 en Madrid.
    candidatos = [
        Candidate(1, dt.datetime(2026, 7, 1, 20, 0, tzinfo=UTC)),
        Candidate(2, dt.datetime(2026, 7, 1, 23, 30, tzinfo=UTC)),
    ]
    politica = RetentionPolicy(last=0, daily=2)
    assert set(retained(candidatos, politica, ZoneInfo("UTC"))) == {2}
    assert set(retained(candidatos, politica, MADRID)) == {1, 2}


def test_sin_candidatos_o_politica_vacia() -> None:
    assert retained([], RetentionPolicy(last=3, daily=7), MADRID) == {}
    candidatos = _diarios(3, dt.datetime(2026, 1, 1, 6, tzinfo=UTC))
    assert retained(candidatos, RetentionPolicy(last=0), MADRID) == {}


def test_json_de_ida_y_vuelta() -> None:
    politica = RetentionPolicy(last=2, daily=7, weekly=4, monthly=12)
    assert RetentionPolicy.from_json(politica.to_json()) == politica
    assert RetentionPolicy.from_json({"last": 5}) == RetentionPolicy(last=5)
