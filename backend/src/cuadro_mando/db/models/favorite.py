"""Favoritos de cada usuario: cuadros, consultas, tablas internas y datos combinados (#121)."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import BigInteger, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from cuadro_mando.db.base import Base
from cuadro_mando.db.types import UTCDateTime, utcnow


class UserFavorite(Base):
    """Objeto marcado como favorito por un usuario.

    Sin clave foránea al objeto, como ``ObjectGrant``: al borrar un objeto se borran sus favoritos
    con ``cuadro_mando.auth.authz.delete_object_grants``, junto con sus permisos. Si el usuario deja
    de poder ver el objeto, la marca se conserva pero no se le muestra.
    """

    __tablename__ = "user_favorite"
    __table_args__ = (Index(None, "object_type", "object_id"),)

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True
    )
    object_type: Mapped[str] = mapped_column(String(30), primary_key=True)
    object_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
