"""Retención de snapshots Abuelo-Padre-Hijo (diaria, semanal y mensual).

De los snapshots correctos de un dataset se conservan:

- los ``last`` más recientes, siempre;
- el último de cada uno de los ``daily`` días más recientes que tienen alguno;
- el último de cada una de las ``weekly`` semanas (ISO, de lunes a domingo) más recientes;
- el último de cada uno de los ``monthly`` meses más recientes.

Los periodos se cuentan entre los que tienen snapshots, no hacia atrás desde hoy: si una consulta
deja de ejecutarse, su historial no desaparece con el paso del tiempo. Los días, semanas y meses se
calculan en la zona horaria indicada (la de la planificación de la consulta o la general).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo


class RetentionReason(StrEnum):
    LAST = "last"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"


@dataclass(frozen=True, slots=True)
class RetentionPolicy:
    last: int
    daily: int = 0
    weekly: int = 0
    monthly: int = 0

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> RetentionPolicy:
        return cls(
            last=int(data["last"]),
            daily=int(data.get("daily", 0)),
            weekly=int(data.get("weekly", 0)),
            monthly=int(data.get("monthly", 0)),
        )

    def to_json(self) -> dict[str, int]:
        return {
            "last": self.last,
            "daily": self.daily,
            "weekly": self.weekly,
            "monthly": self.monthly,
        }


@dataclass(frozen=True, slots=True)
class Candidate:
    id: int
    at: dt.datetime
    """Momento del snapshot (con zona horaria)."""


def _period_keepers(
    ordered: Sequence[Candidate], count: int, key: Callable[[dt.datetime], Hashable]
) -> list[int]:
    """El primero (el más reciente) de cada uno de los ``count`` periodos más recientes."""
    keepers: list[int] = []
    seen: set[Hashable] = set()
    for candidate in ordered:
        if len(seen) >= count:
            break
        period = key(candidate.at)
        if period not in seen:
            seen.add(period)
            keepers.append(candidate.id)
    return keepers


def _day(at: dt.datetime) -> Hashable:
    return at.date()


def _week(at: dt.datetime) -> Hashable:
    iso = at.isocalendar()
    return (iso.year, iso.week)


def _month(at: dt.datetime) -> Hashable:
    return (at.year, at.month)


def retained(
    candidates: Iterable[Candidate], policy: RetentionPolicy, tz: ZoneInfo
) -> dict[int, set[RetentionReason]]:
    """Snapshots que se conservan con ``policy`` y por qué (un snapshot puede tener varias
    razones). Los que no aparecen se pueden borrar."""
    ordered = sorted(
        ((Candidate(c.id, c.at.astimezone(tz))) for c in candidates),
        key=lambda c: (c.at, c.id),
        reverse=True,
    )
    reasons: dict[int, set[RetentionReason]] = {}

    def keep(ids: Iterable[int], reason: RetentionReason) -> None:
        for snapshot_id in ids:
            reasons.setdefault(snapshot_id, set()).add(reason)

    keep((c.id for c in ordered[: policy.last]), RetentionReason.LAST)
    keep(_period_keepers(ordered, policy.daily, _day), RetentionReason.DAILY)
    keep(_period_keepers(ordered, policy.weekly, _week), RetentionReason.WEEKLY)
    keep(_period_keepers(ordered, policy.monthly, _month), RetentionReason.MONTHLY)
    return reasons
