"""Destacados de la página de inicio (#121): objetos que la administración muestra a todos o a
unos roles."""

from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from cuadro_mando.db.base import Base, IdMixin
from cuadro_mando.db.models.role import Role  # noqa: F401 (la FK necesita su tabla registrada)


class HomeFeatured(IdMixin, Base):
    """Un objeto destacado para un rol (o para todos, sin rol).

    Un destacado para varios roles son varias filas con la misma posición. Al borrar el rol se
    borran sus filas; al borrar el objeto, ``cuadro_mando.auth.authz.delete_object_grants``.
    Destacar no da permisos: solo lo ve quien además puede ver el objeto.
    """

    __tablename__ = "home_featured"
    __table_args__ = (Index(None, "object_type", "object_id"),)

    object_type: Mapped[str] = mapped_column(String(30))
    object_id: Mapped[int] = mapped_column(BigInteger)
    role_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("app_role.id", ondelete="CASCADE"), index=True
    )
    """``None``: para todos."""
    position: Mapped[int] = mapped_column(Integer)
