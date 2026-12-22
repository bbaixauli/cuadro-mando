"""API pública v1 (``/api/v1``)."""

from fastapi import APIRouter

from cuadro_mando.api.v1 import info

router = APIRouter(prefix="/api/v1")
router.include_router(info.router)
