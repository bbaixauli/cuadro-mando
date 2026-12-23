"""API pública v1 (``/api/v1``)."""

from fastapi import APIRouter

from cuadro_mando.api.v1 import audit, auth, connections, explorer, info, roles, tokens, users

router = APIRouter(prefix="/api/v1")
router.include_router(info.router)
router.include_router(auth.router)
router.include_router(users.router)
router.include_router(roles.router)
router.include_router(tokens.router)
router.include_router(audit.router)
router.include_router(connections.router)
router.include_router(explorer.router)
