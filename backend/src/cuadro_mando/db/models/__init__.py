"""Modelos de la BBDD interna.

Importa aquí cada módulo de modelos para que Alembic los detecte en la autogeneración.
"""

from cuadro_mando.db.base import Base
from cuadro_mando.db.models.app_config import AppConfig

__all__ = ["AppConfig", "Base"]
