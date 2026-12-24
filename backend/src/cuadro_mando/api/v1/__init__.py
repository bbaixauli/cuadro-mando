"""API pública v1 (``/api/v1``)."""

from fastapi import APIRouter

from cuadro_mando.api.v1 import (
    appearance,
    assistant,
    audit,
    auth,
    connections,
    dashboards,
    datasets,
    deliveries,
    delivery_targets,
    explorer,
    exports,
    favorites,
    home,
    home_settings,
    info,
    ldap,
    llm,
    public,
    queries,
    roles,
    schedules,
    security,
    settings,
    sharing,
    system,
    tables,
    tokens,
    users,
)

router = APIRouter(prefix="/api/v1")
router.include_router(info.router)
router.include_router(appearance.router)
router.include_router(settings.router)
router.include_router(auth.router)
router.include_router(users.router)
router.include_router(roles.router)
router.include_router(ldap.router)
router.include_router(tokens.router)
router.include_router(audit.router)
router.include_router(connections.router)
router.include_router(delivery_targets.router)
router.include_router(explorer.router)
router.include_router(queries.router)
router.include_router(sharing.router)
router.include_router(datasets.router)
router.include_router(exports.router)
router.include_router(security.router)
router.include_router(schedules.router)
router.include_router(deliveries.router)
router.include_router(tables.router)
router.include_router(favorites.router)
router.include_router(home.router)
router.include_router(home_settings.router)
router.include_router(dashboards.router)
router.include_router(llm.router)
router.include_router(assistant.router)
router.include_router(system.router)
router.include_router(public.router)
