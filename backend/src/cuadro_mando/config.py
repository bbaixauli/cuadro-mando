"""Configuración de la aplicación a partir de variables de entorno (prefijo ``CM_``).

Los valores anidados usan ``__`` como separador, p. ej. ``CM_DATABASE__URL``.
"""

from __future__ import annotations

import re
import ssl
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from cuadro_mando.datasets.retention import RetentionPolicy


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
    pool_size: int = Field(default=5, description="Conexiones permanentes del pool por proceso.")
    max_overflow: int = Field(
        default=10, description="Conexiones adicionales que se abren en picos de uso."
    )
    pool_recycle_seconds: int = Field(
        default=1800,
        description="Renueva las conexiones más antiguas (cortafuegos que cortan las inactivas).",
    )
    echo: bool = Field(default=False, description="Registrar cada sentencia SQL (solo depuración).")
    oracle_compat_version: tuple[int, ...] = Field(
        default=(19,),
        description=(
            "Versión de Oracle con la que se comporta el dialecto aunque el servidor sea más "
            "moderno. Garantiza que el esquema generado sea compatible con 19c."
        ),
    )


class RedisSettings(BaseModel):
    """Redis: cola de trabajos y caché."""

    url: SecretStr = Field(
        default=SecretStr("redis://localhost:6379/0"),
        description="redis://[usuario:clave@]host:puerto/bbdd (rediss:// con TLS).",
    )


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LogFormat(StrEnum):
    JSON = "json"
    CONSOLE = "console"


class ApiSettings(BaseModel):
    """Servidor HTTP de la API."""

    host: str = Field(
        default="0.0.0.0",  # noqa: S104 (se ejecuta en contenedor)
        description="Dirección en la que escucha la API.",
    )
    port: int = Field(default=8000, description="Puerto de la API (también lo usa el healthcheck).")
    root_path: str = Field(
        default="", description="Prefijo si la API se publica tras un proxy inverso en una subruta."
    )
    workers: int = Field(default=1, ge=1, description="Procesos de la API (uvicorn).")


class AuthSettings(BaseModel):
    """Autenticación y sesiones."""

    session_idle_minutes: int = Field(default=120, description="Caducidad por inactividad.")
    session_max_hours: int = Field(default=12, description="Duración máxima de una sesión.")
    cookie_secure: bool | None = Field(
        default=None, description="Cookies solo por HTTPS. Por defecto, sí en producción."
    )
    password_min_length: int = Field(
        default=12, description="Longitud mínima de las contraseñas de usuarios locales."
    )
    password_min_classes: int = Field(
        default=3,
        ge=0,
        le=4,
        description="Tipos de carácter exigidos (minúsculas, mayúsculas, dígitos, otros).",
    )
    max_failed_logins: int = Field(default=5, description="Intentos fallidos antes de bloquear.")
    lockout_minutes: int = Field(
        default=15, description="Minutos de bloqueo; un superusuario puede desbloquear antes."
    )
    api_token_max_days: int = Field(
        default=365, ge=1, description="Caducidad máxima de los tokens de API."
    )
    initial_admin_username: str = Field(
        default="admin", description="Nombre del superusuario que se crea al arrancar."
    )
    initial_admin_password: SecretStr | None = Field(
        default=None,
        description=(
            "Si se define y no existe ningún usuario, se crea un superusuario con esta contraseña "
            "(deberá cambiarla en el primer acceso). Sin valor no se crea."
        ),
    )


class LdapBindMode(StrEnum):
    DIRECT = "direct"
    """Bind directo con ``user_dn_template`` (``uid={username},ou=…`` o ``{username}@dominio``)."""
    SEARCH = "search"
    """Búsqueda del usuario con la cuenta de servicio y bind con su DN."""


def _split_list(value: object) -> object:
    """Listas en variables de entorno separadas por comas (también se acepta JSON)."""
    if isinstance(value, str):
        value = value.strip()
        if value.startswith("["):
            import json  # noqa: PLC0415

            return json.loads(value)
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


CommaList = Annotated[list[str], NoDecode]


def check_pem(value: str | None) -> str | None:
    """Certificados de CA en PEM (texto): se comprueba que se pueden cargar."""
    if value is None or not value.strip():
        return None
    try:
        ssl.create_default_context(cadata=value.strip())
    except (ssl.SSLError, ValueError) as exc:
        msg = "No es un certificado de CA en PEM válido (-----BEGIN CERTIFICATE-----…)"
        raise ValueError(msg) from exc
    return value.strip() + "\n"


def tls_context(ca_file: Path | None, ca_pem: str | None, *, verify: bool) -> ssl.SSLContext:
    """Contexto TLS de cliente: las CA del sistema, la del fichero y la del PEM."""
    context = ssl.create_default_context(cafile=str(ca_file) if ca_file else None)
    if ca_pem:
        context.load_verify_locations(cadata=ca_pem)
    if not verify:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


class LdapSettings(BaseModel):
    """Autenticación contra LDAP / Active Directory."""

    enabled: bool = Field(default=False, description="Permite entrar con usuarios del directorio.")
    urls: CommaList = Field(
        default_factory=list,
        description="ldap:// o ldaps://, separadas por comas; las siguientes son de respaldo.",
    )
    start_tls: bool = Field(default=False, description="StartTLS sobre ldap://.")
    ca_file: Path | None = Field(
        default=None, description="CA para validar el servidor (por defecto, las del sistema)."
    )
    ca_pem: str | None = Field(
        default=None,
        description="CA en PEM (el texto del certificado), además de las del sistema y ca_file.",
    )
    tls_verify: bool = Field(default=True, description="Desactivar solo para pruebas.")
    timeout_seconds: int = Field(
        default=10, ge=1, description="Tiempo máximo de conexión y de cada operación."
    )
    bind_mode: LdapBindMode = Field(
        default=LdapBindMode.SEARCH,
        description=(
            "search: busca el usuario con la cuenta de servicio y valida su contraseña con su DN. "
            "direct: valida la contraseña con el DN de user_dn_template."
        ),
    )
    user_dn_template: str | None = Field(
        default=None,
        description="Modo direct: uid={username},ou=usuarios,dc=… o {username}@dominio (AD).",
    )
    bind_dn: str | None = Field(
        default=None,
        description="Cuenta de servicio: obligatoria en modo search; en direct, para leer grupos.",
    )
    bind_password: SecretStr | None = Field(
        default=None, description="Contraseña de la cuenta de servicio."
    )
    user_search_base: str = Field(
        default="", description="DN desde el que se buscan los usuarios (obligatorio con LDAP)."
    )
    user_search_filter: str = Field(
        default="(uid={username})",
        description="AD: (sAMAccountName={username}) o (userPrincipalName={username}).",
    )
    display_name_attribute: str = Field(
        default="cn", description="Atributo con el nombre a mostrar (AD: displayName)."
    )
    email_attribute: str = Field(default="mail", description="Atributo con el correo.")
    extra_attributes: CommaList = Field(
        default_factory=list,
        description="Atributos que se guardan en el usuario (p. ej. para reglas de fila).",
    )
    group_search_base: str | None = Field(
        default=None, description="Sin valor no se leen grupos (ni se sincronizan roles)."
    )
    group_filter: str = Field(
        default="(|(objectClass=groupOfNames)(objectClass=groupOfUniqueNames)(objectClass=group))",
        description="Filtro de los objetos que son grupos.",
    )
    group_member_attribute: str = Field(
        default="member", description="Atributo del grupo con los DN de sus miembros."
    )
    group_name_attribute: str = Field(
        default="cn", description="Atributo con el nombre del grupo (el que se asocia a roles)."
    )
    nested_groups: bool = Field(
        default=True, description="Incluir grupos de grupos (búsqueda recursiva, hasta 10 niveles)."
    )
    ad_matching_rule_in_chain: bool = Field(
        default=False,
        description="AD: resolver grupos anidados en el servidor (LDAP_MATCHING_RULE_IN_CHAIN).",
    )
    required_group: str | None = Field(
        default=None, description="Solo pueden entrar los miembros de este grupo (DN o nombre)."
    )
    auto_create_users: bool = Field(
        default=True,
        description="Alta automática en el primer acceso; si no, hay que darlos de alta antes.",
    )

    @model_validator(mode="before")
    @classmethod
    def _split_lists(cls, data: object) -> object:
        if isinstance(data, dict):
            for key in ("urls", "extra_attributes"):
                if key in data:
                    data[key] = _split_list(data[key])
        return data

    @field_validator("ca_pem")
    @classmethod
    def _pem(cls, value: str | None) -> str | None:
        return check_pem(value)

    @model_validator(mode="after")
    def _check(self) -> LdapSettings:
        if not self.enabled:
            return self
        if not self.urls:
            raise ValueError("CM_LDAP__URLS es obligatorio si LDAP está activado")
        if self.bind_mode == LdapBindMode.DIRECT and not self.user_dn_template:
            raise ValueError("El modo direct necesita CM_LDAP__USER_DN_TEMPLATE")
        if self.bind_mode == LdapBindMode.SEARCH and not (self.bind_dn and self.bind_password):
            raise ValueError("El modo search necesita CM_LDAP__BIND_DN y CM_LDAP__BIND_PASSWORD")
        if not self.user_search_base:
            raise ValueError("CM_LDAP__USER_SEARCH_BASE es obligatorio si LDAP está activado")
        return self


class SecretsSettings(BaseModel):
    """Cifrado de secretos guardados en la BBDD interna (contraseñas de las fuentes de datos).

    La clave maestra son 32 bytes en base64 (``openssl rand -base64 32``). Para rotarla se pone la
    nueva en ``master_key``, la anterior en ``previous_keys`` y se ejecuta
    ``cuadro-mando-db rotate-secrets``; después se puede quitar la anterior.
    """

    master_key: SecretStr | None = Field(
        default=None,
        description="Clave maestra: 32 bytes en base64 (openssl rand -base64 32).",
    )
    master_key_file: Path | None = Field(
        default=None, description="Fichero con la clave maestra (p. ej. un secreto de Docker)."
    )
    previous_keys: Annotated[list[SecretStr], NoDecode] = Field(
        default_factory=list,
        description="Claves anteriores, separadas por comas: solo para descifrar.",
    )

    @model_validator(mode="before")
    @classmethod
    def _split_lists(cls, data: object) -> object:
        if isinstance(data, dict) and "previous_keys" in data:
            data["previous_keys"] = _split_list(data["previous_keys"])
        return data

    @model_validator(mode="after")
    def _check(self) -> SecretsSettings:
        if self.master_key is not None and self.master_key_file is not None:
            raise ValueError("Usa CM_SECRETS__MASTER_KEY o CM_SECRETS__MASTER_KEY_FILE, no ambas")
        return self

    def current_key(self) -> str | None:
        if self.master_key_file is not None:
            return self.master_key_file.read_text(encoding="utf-8").strip()
        return self.master_key.get_secret_value() if self.master_key else None


class StorageBackend(StrEnum):
    LOCAL = "local"
    S3 = "s3"


class StorageSettings(BaseModel):
    """Dónde se guardan los datasets (ficheros Parquet): volumen local o almacenamiento S3.

    S3 admite servicios compatibles (MinIO, Ceph…) con ``s3_endpoint``, una CA propia con
    ``s3_ca_file`` y un proxy con ``s3_proxy`` (no se usan las variables ``HTTPS_PROXY``).
    """

    backend: StorageBackend = Field(
        default=StorageBackend.LOCAL, description="local (directorio o volumen) o s3."
    )
    path: Path = Field(
        default=Path("data/datasets"), description="Directorio de los datasets (backend local)."
    )
    s3_bucket: str | None = Field(default=None, description="Bucket (obligatorio con s3).")
    s3_prefix: str = Field(default="datasets", description="Prefijo de las claves en el bucket.")
    s3_endpoint: str | None = Field(
        default=None, description="Host[:puerto] de un servicio compatible (sin esquema)."
    )
    s3_scheme: str = Field(
        default="https", pattern="^https?$", description="https o http (con s3_endpoint)."
    )
    s3_region: str | None = Field(default=None, description="Región (p. ej. eu-west-1).")
    s3_access_key: SecretStr | None = Field(
        default=None, description="Clave de acceso (sin ella, la cadena estándar de AWS)."
    )
    s3_secret_key: SecretStr | None = Field(default=None, description="Clave secreta.")
    s3_ca_file: Path | None = Field(default=None, description="CA en PEM para el endpoint.")
    s3_proxy: str | None = Field(
        default=None, description="Proxy HTTP(S), p. ej. http://proxy:3128"
    )
    s3_force_path_style: bool = Field(
        default=True, description="Rutas tipo endpoint/bucket/clave (lo habitual fuera de AWS)."
    )

    @model_validator(mode="after")
    def _check(self) -> StorageSettings:
        if self.backend is StorageBackend.S3 and not self.s3_bucket:
            raise ValueError("Con CM_STORAGE__BACKEND=s3 hay que indicar CM_STORAGE__S3_BUCKET")
        return self


class DatasetsSettings(BaseModel):
    """Snapshots de consultas y consultas sobre ellos (DuckDB)."""

    keep_snapshots: int = Field(
        default=3,
        ge=1,
        le=1000,
        description="Snapshots correctos más recientes que se conservan siempre por consulta.",
    )
    retention_daily: int = Field(
        default=0,
        ge=0,
        le=3660,
        description="Retención diaria: el último snapshot de cada uno de estos días más recientes.",
    )
    retention_weekly: int = Field(
        default=0, ge=0, le=520, description="Retención semanal: el último de cada semana (ISO)."
    )
    retention_monthly: int = Field(
        default=0, ge=0, le=1200, description="Retención mensual: el último de cada mes."
    )
    query_max_rows: int = Field(
        default=10_000, ge=1, le=1_000_000, description="Filas como máximo por consulta."
    )
    duckdb_memory_limit: str = Field(
        default="1GB", pattern=r"^\d+(\.\d+)?\s*[KMGT]i?B$", description="Memoria de DuckDB."
    )
    duckdb_threads: int = Field(
        default=2, ge=1, le=64, description="Hilos de DuckDB por consulta sobre un dataset."
    )
    write_row_group_size: int = Field(
        default=100_000, ge=1000, description="Filas por grupo en los ficheros Parquet."
    )
    export_max_rows: int = Field(
        default=1_000_000, ge=1, le=50_000_000, description="Filas como máximo por exportación."
    )

    def retention(self) -> RetentionPolicy:
        """Política de retención general (la de las consultas que no definen la suya)."""
        return RetentionPolicy(
            last=self.keep_snapshots,
            daily=self.retention_daily,
            weekly=self.retention_weekly,
            monthly=self.retention_monthly,
        )

    export_sync_max_rows: int = Field(
        default=100_000,
        ge=0,
        description="Por encima de estas filas, la exportación la prepara un worker y se avisa.",
    )
    export_ttl_hours: int = Field(
        default=24, ge=1, le=24 * 30, description="Horas que se conservan las exportaciones."
    )


class TablesSettings(BaseModel):
    """Tablas internas."""

    max_rows: int = Field(
        default=100_000, ge=1, le=5_000_000, description="Filas como máximo por tabla interna."
    )
    import_max_bytes: int = Field(
        default=20 * 1024 * 1024, ge=1024, description="Tamaño máximo de un fichero a importar."
    )


class AuditSettings(BaseModel):
    """Auditoría: retención, llamadas a la API y exportación."""

    retention_days: int = Field(
        default=365,
        ge=0,
        le=36_500,
        description="Días que se conservan los eventos; 0, sin purga (se guardan siempre).",
    )
    purge_cron: str = Field(
        default="30 3 * * *",
        description="Cuándo purga el planificador los eventos antiguos (cron, zona del worker).",
    )
    api_calls: bool = Field(
        default=True, description="Registrar cada llamada a la API hecha con un token."
    )
    export_max_rows: int = Field(
        default=100_000, ge=1, le=1_000_000, description="Eventos como máximo por exportación."
    )
    dataset_days: int = Field(
        default=90, ge=1, le=3660, description="Días de eventos en el dataset de uso."
    )
    dataset_cron: str = Field(
        default="*/15 * * * *",
        description="Cuándo regenera el planificador el dataset de uso (cron, zona del worker).",
    )


class MailSecurity(StrEnum):
    STARTTLS = "starttls"
    """Conexión sin cifrar que pasa a TLS (puerto 587)."""
    TLS = "tls"
    """TLS desde el principio (puerto 465)."""
    NONE = "none"
    """Sin cifrar: solo para servidores internos de confianza."""


class MailSettings(BaseModel):
    """Correo: servidor SMTP de los envíos y enlaces públicos de los ficheros grandes (#100)."""

    enabled: bool = Field(default=False, description="Permite los envíos por correo.")
    host: str | None = Field(default=None, description="Servidor SMTP, p. ej. smtp.empresa.local")
    port: int = Field(default=587, ge=1, le=65535, description="Puerto: 587 (STARTTLS), 465 (TLS).")
    security: MailSecurity = Field(
        default=MailSecurity.STARTTLS, description="starttls, tls o none (sin cifrar)."
    )
    username: str | None = Field(default=None, description="Usuario del servidor (si lo pide).")
    password: SecretStr | None = Field(default=None, description="Contraseña del servidor SMTP.")
    from_address: str | None = Field(
        default=None, description="Remitente de los envíos, p. ej. cuadro-mando@empresa.es"
    )
    from_name: str = Field(default="Cuadro de mando", description="Nombre del remitente.")
    ca_pem: str | None = Field(
        default=None, description="CA del servidor SMTP en PEM, además de las del sistema."
    )
    tls_verify: bool = Field(default=True, description="Desactivar solo para pruebas.")
    timeout_seconds: float = Field(
        default=30, gt=0, le=600, description="Tiempo máximo de cada operación con el servidor."
    )
    max_attachment_mb: int = Field(
        default=10,
        ge=1,
        le=100,
        description="Tamaño máximo del adjunto; por encima, el correo lleva un enlace de descarga.",
    )
    allowed_domains: CommaList = Field(
        default_factory=list,
        description="Dominios a los que se puede enviar, separados por comas; vacío, cualquiera.",
    )
    public_url: str | None = Field(
        default=None,
        description="URL pública de la aplicación para los enlaces, p. ej. https://cuadro.empresa.es",
    )
    link_days: int = Field(
        default=7, ge=1, le=90, description="Días que vale un enlace público de descarga."
    )

    @model_validator(mode="before")
    @classmethod
    def _split_lists(cls, data: object) -> object:
        if isinstance(data, dict) and "allowed_domains" in data:
            data["allowed_domains"] = _split_list(data["allowed_domains"])
        return data

    @field_validator("allowed_domains")
    @classmethod
    def _domains(cls, value: list[str]) -> list[str]:
        domains = [d.strip().lower().lstrip("@") for d in value if d.strip()]
        for domain in domains:
            if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domain):
                raise ValueError(f"Dominio no válido: {domain}")
        return domains

    @field_validator("public_url")
    @classmethod
    def _url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip().rstrip("/")
        if not re.fullmatch(r"https?://[^\s/]+(/\S*)?", value):
            raise ValueError("Debe empezar por https:// (o http://)")
        return value

    @field_validator("ca_pem")
    @classmethod
    def _pem(cls, value: str | None) -> str | None:
        return check_pem(value)

    @model_validator(mode="after")
    def _check(self) -> MailSettings:
        if self.enabled and not (self.host and self.from_address):
            raise ValueError("Con el correo activado hay que indicar el servidor y el remitente")
        if self.from_address and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", self.from_address):
            raise ValueError(f"Remitente no válido: {self.from_address}")
        return self

    def allows(self, address: str) -> bool:
        """``address`` está en un dominio permitido (o no hay lista)."""
        if not self.allowed_domains:
            return True
        domain = address.rsplit("@", 1)[-1].lower()
        return any(domain == d or domain.endswith("." + d) for d in self.allowed_domains)


class LlmDataPolicy(StrEnum):
    """Qué datos se envían al LLM.

    ``strict`` supone que el modelo puede estar en un tercero; ``local`` lo declara quien
    configura la aplicación cuando el modelo no sale de su infraestructura.
    """

    STRICT = "strict"
    LOCAL = "local"


@dataclass(frozen=True, slots=True)
class LlmLimits:
    """Límites efectivos del envío de datos al LLM (según la política y los ajustes)."""

    policy: LlmDataPolicy
    datasets_allowed_by_default: bool
    sample_rows: int
    component_rows: int
    example_values: int
    context_chars: int


_LIMITS = {
    LlmDataPolicy.STRICT: {
        "sample_rows": 20,
        "component_rows": 50,
        "example_values": 0,
        "context_chars": 30_000,
    },
    LlmDataPolicy.LOCAL: {
        "sample_rows": 100,
        "component_rows": 200,
        "example_values": 5,
        "context_chars": 60_000,
    },
}


def _by_policy(name: str) -> str:
    strict, local = _LIMITS[LlmDataPolicy.STRICT][name], _LIMITS[LlmDataPolicy.LOCAL][name]
    return f" Sin valor, el de la política: {strict} (strict) o {local} (local)."


class LlmSettings(BaseModel):
    """Funciones con LLM a través de un proxy LiteLLM (API compatible con OpenAI).

    Desactivadas por defecto. Sin ``proxy`` se usan ``HTTPS_PROXY`` / ``NO_PROXY``; ``ca_file``
    añade una CA propia a las del sistema (que ya incluyen las montadas en ``/certs``).
    """

    enabled: bool = Field(default=False, description="Activa las funciones con LLM.")
    base_url: str | None = Field(
        default=None, description="URL del proxy LiteLLM, p. ej. https://litellm.empresa.local"
    )
    api_key: SecretStr | None = Field(default=None, description="Clave virtual de LiteLLM.")
    model: str | None = Field(
        default=None, description="Modelo por defecto (nombre del modelo en LiteLLM)."
    )
    model_sql: str | None = Field(default=None, description="Modelo del asistente de consultas.")
    model_dashboard: str | None = Field(
        default=None, description="Modelo del asistente de cuadros de mando."
    )
    model_analysis: str | None = Field(default=None, description="Modelo del análisis de datos.")
    timeout_seconds: float = Field(
        default=120, gt=0, le=1800, description="Tiempo máximo de una respuesta del LLM."
    )
    max_tokens: int = Field(default=2000, ge=1, le=200_000, description="Tokens de respuesta.")
    temperature: float = Field(
        default=0.2, ge=0, le=2, description="Temperatura: más baja, respuestas más deterministas."
    )
    proxy: str | None = Field(
        default=None, description="Proxy HTTP(S) solo para el LLM, p. ej. http://proxy:3128"
    )
    ca_file: Path | None = Field(default=None, description="CA en PEM del proxy LiteLLM.")
    ca_pem: str | None = Field(
        default=None,
        description="CA del proxy LiteLLM en PEM (el texto del certificado), además de ca_file.",
    )
    tls_verify: bool = Field(default=True, description="Desactivar solo para pruebas.")
    data_policy: LlmDataPolicy = Field(
        default=LlmDataPolicy.STRICT,
        description=(
            "strict: los asistentes solo envían estructura y el análisis se permite dataset a "
            "dataset. local (modelo en la propia infraestructura): análisis permitido por "
            "defecto, muestras mayores y valores de ejemplo en los asistentes."
        ),
    )
    sample_rows: int | None = Field(
        default=None,
        ge=0,
        le=1000,
        description="Filas de muestra del análisis de un dataset." + _by_policy("sample_rows"),
    )
    component_rows: int | None = Field(
        default=None,
        ge=1,
        le=5000,
        description="Filas por componente al analizar un cuadro." + _by_policy("component_rows"),
    )
    example_values: int | None = Field(
        default=None,
        ge=0,
        le=20,
        description="Valores de ejemplo por columna en los asistentes (solo en modo local)."
        + _by_policy("example_values"),
    )
    context_chars: int | None = Field(
        default=None,
        ge=1000,
        le=1_000_000,
        description="Tamaño máximo del contexto del análisis." + _by_policy("context_chars"),
    )

    @field_validator("ca_pem")
    @classmethod
    def _pem(cls, value: str | None) -> str | None:
        return check_pem(value)

    @model_validator(mode="after")
    def _check(self) -> LlmSettings:
        if self.enabled and not self.base_url:
            raise ValueError("Con CM_LLM__ENABLED=true hay que indicar CM_LLM__BASE_URL")
        return self

    def limits(self) -> LlmLimits:
        defaults = _LIMITS[self.data_policy]
        local = self.data_policy == LlmDataPolicy.LOCAL

        def pick(name: str) -> int:
            value = getattr(self, name)
            return defaults[name] if value is None else int(value)

        return LlmLimits(
            policy=self.data_policy,
            datasets_allowed_by_default=local,
            sample_rows=pick("sample_rows"),
            component_rows=pick("component_rows"),
            # En modo estricto los asistentes nunca envían datos, aunque se configure.
            example_values=pick("example_values") if local else 0,
            context_chars=pick("context_chars"),
        )


class WorkerSettings(BaseModel):
    """Planificador y workers que ejecutan las consultas (Dramatiq sobre Redis)."""

    timezone: str = Field(
        default="Europe/Madrid", description="Zona horaria por defecto de las planificaciones."
    )
    threads: int = Field(default=2, ge=1, le=64, description="Hilos por proceso worker.")
    max_retries: int = Field(
        default=3, ge=0, le=20, description="Reintentos por defecto si falla la fuente."
    )
    min_backoff_seconds: int = Field(
        default=30, ge=1, description="Espera antes del 1.er reintento."
    )
    max_backoff_seconds: int = Field(
        default=900, ge=1, description="Espera máxima entre reintentos."
    )
    busy_retry_seconds: int = Field(
        default=15, ge=1, description="Espera si la conexión ya tiene el máximo de consultas."
    )
    sync_seconds: int = Field(
        default=30,
        ge=5,
        description="Cada cuánto lee el planificador los cambios de planificación.",
    )
    lock_seconds: int = Field(
        default=60, ge=10, description="Validez del cerrojo del planificador (instancia única)."
    )
    queue: str = Field(
        default="consultas",
        pattern=r"^[a-z0-9_-]+$",
        description="Cola de Redis (una distinta por instalación si comparten Redis).",
    )


class ConnectionsSettings(BaseModel):
    """Conexiones a las fuentes de datos."""

    test_timeout_seconds: int = Field(
        default=10, ge=1, le=120, description="Tiempo máximo de «probar conexión»."
    )
    connect_timeout_seconds: int = Field(
        default=15, ge=1, le=300, description="Tiempo máximo para conectar con una fuente."
    )
    query_timeout_seconds: int = Field(
        default=600, ge=1, description="Tiempo máximo de una consulta (por defecto)."
    )
    max_rows: int = Field(
        default=5_000_000,
        ge=1,
        description="Filas como máximo de un resultado (por defecto); se marca como truncado.",
    )
    fetch_batch_size: int = Field(
        default=10_000, ge=100, le=1_000_000, description="Filas que se leen de la fuente por lote."
    )
    pool_max_size: int = Field(
        default=4, ge=1, le=100, description="Consultas simultáneas por conexión (por defecto)."
    )
    pool_acquire_timeout_seconds: float = Field(
        default=30,
        ge=0,
        description="Espera máxima por una conexión libre (después, 503 connection_busy).",
    )
    pool_idle_seconds: float = Field(
        default=300, ge=0, description="Se cierran las conexiones inactivas más tiempo."
    )
    schema_cache_seconds: int = Field(
        default=3600, ge=0, description="Caché de esquemas, tablas y columnas de las fuentes."
    )
    preview_rows: int = Field(
        default=100, ge=1, le=10_000, description="Filas por defecto de la vista previa."
    )
    preview_max_rows: int = Field(
        default=1000, ge=1, le=10_000, description="Filas como máximo de la vista previa."
    )
    preview_timeout_seconds: int = Field(
        default=30, ge=1, le=3600, description="Tiempo máximo de la vista previa."
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CM_",
        env_nested_delimiter="__",
        env_file=".env",
        extra="ignore",
    )

    environment: Environment = Field(
        default=Environment.PRODUCTION,
        description="En production se ocultan /api/docs y las cookies son solo HTTPS.",
    )
    log_level: str = Field(
        default="INFO", description="DEBUG, INFO, WARNING o ERROR (los logs van a la salida)."
    )
    log_format: LogFormat = Field(
        default=LogFormat.JSON, description="json (una línea por evento) o console (legible)."
    )
    api: ApiSettings = ApiSettings()
    database: DatabaseSettings = DatabaseSettings()
    redis: RedisSettings = RedisSettings()
    auth: AuthSettings = AuthSettings()
    ldap: LdapSettings = LdapSettings()
    secrets: SecretsSettings = SecretsSettings()
    connections: ConnectionsSettings = ConnectionsSettings()
    storage: StorageSettings = StorageSettings()
    datasets: DatasetsSettings = DatasetsSettings()
    tables: TablesSettings = TablesSettings()
    worker: WorkerSettings = WorkerSettings()
    audit: AuditSettings = AuditSettings()
    llm: LlmSettings = LlmSettings()
    mail: MailSettings = MailSettings()

    @property
    def cookie_secure(self) -> bool:
        if self.auth.cookie_secure is not None:
            return self.auth.cookie_secure
        return self.environment is Environment.PRODUCTION


@lru_cache
def get_settings() -> Settings:
    return Settings()
