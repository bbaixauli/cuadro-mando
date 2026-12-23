from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

import cuadro_mando
from cuadro_mando.api.deps import SettingsDep

router = APIRouter(tags=["sistema"])


class InfoResponse(BaseModel):
    name: str
    version: str
    environment: str
    ldap_enabled: bool


@router.get("/info", response_model=InfoResponse, summary="Información de la aplicación")
def info(settings: SettingsDep) -> InfoResponse:
    return InfoResponse(
        name="cuadro-mando",
        version=cuadro_mando.__version__,
        environment=settings.environment,
        ldap_enabled=settings.ldap.enabled,
    )
