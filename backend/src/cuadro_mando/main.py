"""Punto de entrada de la API.

``uvicorn --factory cuadro_mando.main:create_app`` o el script ``cuadro-mando-api``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

import redis
import sqlalchemy as sa
import structlog
import uvicorn
from fastapi import FastAPI

import cuadro_mando
from cuadro_mando.api import health, v1
from cuadro_mando.api.errors import ErrorResponse, register_error_handlers
from cuadro_mando.api.health import HealthCheck
from cuadro_mando.api.middleware import RequestContextMiddleware
from cuadro_mando.auth.ldap import LdapAuthenticator
from cuadro_mando.auth.service import ensure_initial_admin
from cuadro_mando.config import Environment, Settings, get_settings
from cuadro_mando.connectors.pool import PoolRegistry
from cuadro_mando.crypto import SecretBox
from cuadro_mando.datasets.storage import storage_from_settings
from cuadro_mando.db.engine import engine_from_settings, session_factory
from cuadro_mando.diagnostics.config import log_config_issues
from cuadro_mando.jobs.tasks import Jobs
from cuadro_mando.logging_config import configure_logging
from cuadro_mando.runtime_settings import SettingsProvider
from cuadro_mando.schema_cache import SchemaCache

log = structlog.get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = engine_from_settings(settings.database)
        redis_client = redis.Redis.from_url(
            settings.redis.url.get_secret_value(), socket_timeout=5, socket_connect_timeout=5
        )
        app.state.engine = engine
        app.state.session_factory = session_factory(engine)
        provider = SettingsProvider(settings, app.state.session_factory)
        app.state.settings_provider = provider
        if settings.auth.initial_admin_password is not None:
            ensure_initial_admin(app.state.session_factory, settings.auth)
        app.state.redis = redis_client
        app.state.schema_cache = SchemaCache(
            redis_client, settings.connections.schema_cache_seconds
        )
        app.state.storage = storage_from_settings(settings.storage)
        app.state.jobs = Jobs(settings, provider=provider)
        provider.on_change(partial(_apply_runtime, app))

        def check_database() -> None:
            with engine.connect() as conn:
                conn.execute(sa.select(sa.literal(1))).scalar_one()

        def check_redis() -> None:
            redis_client.ping()

        checks: dict[str, HealthCheck] = {"database": check_database, "redis": check_redis}
        app.state.health_checks = checks
        log.info("arranque", version=cuadro_mando.__version__, environment=settings.environment)
        log_config_issues(
            provider.current(), env=settings, stored=provider.stored, box=provider.box
        )
        try:
            yield
        finally:
            app.state.pools.close_all()
            app.state.jobs.close()
            redis_client.close()
            engine.dispose()
            log.info("parada")

    show_docs = settings.environment is not Environment.PRODUCTION
    app = FastAPI(
        title="Cuadro de mando",
        description="API de la aplicación de cuadros de mando y explotación de información.",
        version=cuadro_mando.__version__,
        lifespan=lifespan,
        root_path=settings.api.root_path,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs" if show_docs else None,
        redoc_url="/api/v1/redoc" if show_docs else None,
        responses={
            400: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
        },
    )
    app.state.settings = settings
    app.state.ldap_settings = settings.ldap
    app.state.ldap = LdapAuthenticator(settings.ldap) if settings.ldap.enabled else None
    app.state.secret_box = SecretBox.from_settings(settings.secrets)
    app.state.pools = PoolRegistry(
        acquire_timeout=settings.connections.pool_acquire_timeout_seconds,
        idle_seconds=settings.connections.pool_idle_seconds,
    )
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(v1.router)
    return app


def _apply_runtime(app: FastAPI, settings: Settings) -> None:
    """Lo que se construyó al arrancar sigue a la configuración de la administración."""
    app.state.pools.set_acquire_timeout(settings.connections.pool_acquire_timeout_seconds)
    app.state.schema_cache.ttl_seconds = settings.connections.schema_cache_seconds
    if settings.ldap != app.state.ldap_settings:
        app.state.ldap_settings = settings.ldap
        app.state.ldap = LdapAuthenticator(settings.ldap) if settings.ldap.enabled else None
        log.info("ldap_reconfigurado", activado=settings.ldap.enabled)


def run() -> None:
    """Script ``cuadro-mando-api``: arranca uvicorn con la configuración de entorno."""
    settings = get_settings()
    uvicorn.run(
        "cuadro_mando.main:create_app",
        factory=True,
        host=settings.api.host,
        port=settings.api.port,
        workers=settings.api.workers,
        log_config=None,  # usa la configuración de configure_logging
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
