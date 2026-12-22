"""Configuración de la aplicación a partir de variables de entorno (prefijo ``CM_``).

Los valores anidados usan ``__`` como separador, p. ej. ``CM_DATABASE__URL``.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseModel):
    """BBDD interna (metadatos): PostgreSQL u Oracle ≥ 19c."""

    url: SecretStr = Field(
        default=SecretStr(
            "postgresql+psycopg://cuadro_mando:cuadro_mando@localhost:5432/cuadro_mando"
        ),
        description=(
            "URL SQLAlchemy: postgresql+psycopg://… u oracle+oracledb://u:p@host:1521/?service_name=…"
        ),
    )
    pool_size: int = 5
    max_overflow: int = 10
    pool_recycle_seconds: int = 1800
    echo: bool = False
    oracle_compat_version: tuple[int, ...] = Field(
        default=(19,),
        description=(
            "Versión de Oracle con la que se comporta el dialecto aunque el servidor sea más "
            "moderno. Garantiza que el esquema generado sea compatible con 19c."
        ),
    )


class RedisSettings(BaseModel):
    """Redis: cola de trabajos y caché."""

    url: SecretStr = SecretStr("redis://localhost:6379/0")


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LogFormat(StrEnum):
    JSON = "json"
    CONSOLE = "console"


class ApiSettings(BaseModel):
    host: str = "0.0.0.0"  # noqa: S104 (se ejecuta en contenedor)
    port: int = 8000
    root_path: str = Field(
        default="", description="Prefijo si la API se publica tras un proxy inverso en una subruta."
    )
    workers: int = 1


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CM_",
        env_nested_delimiter="__",
        env_file=".env",
        extra="ignore",
    )

    environment: Environment = Environment.PRODUCTION
    log_level: str = "INFO"
    log_format: LogFormat = LogFormat.JSON
    api: ApiSettings = ApiSettings()
    database: DatabaseSettings = DatabaseSettings()
    redis: RedisSettings = RedisSettings()


@lru_cache
def get_settings() -> Settings:
    return Settings()
