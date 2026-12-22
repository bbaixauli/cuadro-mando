from __future__ import annotations

import datetime as dt

import pytest

from cuadro_mando.auth.tokens import TokenScope, TokenStatus, parse_scopes, token_status
from cuadro_mando.db.models import ApiToken

pytestmark = pytest.mark.unit

AHORA = dt.datetime(2026, 6, 1, tzinfo=dt.UTC)


def test_parse_scopes_ignora_los_desconocidos() -> None:
    assert parse_scopes("read upload antiguo") == {TokenScope.READ, TokenScope.UPLOAD}
    assert parse_scopes("") == frozenset()


@pytest.mark.parametrize(
    ("expires", "revoked", "status"),
    [
        (AHORA + dt.timedelta(days=1), None, TokenStatus.ACTIVE),
        (AHORA, None, TokenStatus.EXPIRED),
        (AHORA + dt.timedelta(days=1), AHORA, TokenStatus.REVOKED),
        (AHORA - dt.timedelta(days=1), AHORA, TokenStatus.REVOKED),
    ],
)
def test_estado(expires: dt.datetime, revoked: dt.datetime | None, status: TokenStatus) -> None:
    token = ApiToken(expires_at=expires, revoked_at=revoked)

    assert token_status(token, AHORA) is status
