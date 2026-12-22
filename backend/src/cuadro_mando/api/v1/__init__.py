"""API pública v1 (``/api/v1``)."""

from fastapi import APIRouter

from cuadro_mando.api.v1 import auth, info, users

router = APIRouter(prefix="/api/v1")
router.include_router(info.router)
router.include_router(auth.router)
router.include_router(users.router)
