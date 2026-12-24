"""Opciones de cada envío (``query_delivery.options``), comunes y por tipo."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]

DEFAULT_SUBJECT = "{consulta} ({fecha})"
DEFAULT_BODY = "Resultado de la consulta «{consulta}» del {fecha}: {filas} filas."


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(v.lower() for v in values if v))


Addresses = Annotated[list[Address], AfterValidator(_unique)]


class CommonOptions(BaseModel):
    """Opciones de todos los tipos de envío."""

    model_config = ConfigDict(extra="forbid")

    csv_delimiter: Literal[",", ";"] = Field(default=",", description="Separador del CSV.")
    zip: bool = Field(default=False, description="Comprimir el fichero en ZIP.")
    failure_emails: Annotated[Addresses, Field(max_length=20)] = Field(
        default_factory=list,
        description="A quién avisar por correo si la ejecución planificada falla.",
    )


class EmailOptions(CommonOptions):
    """Envío por correo: el fichero adjunto o, si es grande, un enlace de descarga."""

    to: Annotated[Addresses, Field(min_length=1, max_length=50)] = Field(
        description="Destinatarios."
    )
    cc: Annotated[Addresses, Field(max_length=50)] = Field(
        default_factory=list, description="Con copia."
    )
    bcc: Annotated[Addresses, Field(max_length=50)] = Field(
        default_factory=list, description="Con copia oculta."
    )
    subject: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = Field(
        default=DEFAULT_SUBJECT, description="Asunto (plantilla)."
    )
    body: Annotated[str, StringConstraints(max_length=5000)] = Field(
        default=DEFAULT_BODY, description="Texto del correo (plantilla)."
    )

    @property
    def recipients(self) -> list[str]:
        return list(dict.fromkeys([*self.to, *self.cc, *self.bcc]))


class FileOptions(CommonOptions):
    """Envío a una carpeta (de red, FTP o SFTP): subcarpeta dentro de la del destino."""

    folder: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = Field(
        default="",
        description="Subcarpeta dentro de la del destino (plantilla, separada por /); se crea si "
        "no existe. Vacía, la del destino.",
    )
