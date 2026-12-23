"""Datos que pasan entre etapas."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class Candidato:
    """Un valor tal como se leyó, sin validar."""

    indicador: str
    periodo_texto: str
    valor_texto: str | None
    ubicacion: dict[str, Any]
    publicada_en: datetime
    problema: str | None = None  # defecto de esquema visto al leer la fila


@dataclass(frozen=True)
class Registro:
    indicador: str
    periodo: date
    valor: Decimal
    valor_texto: str
    ubicacion: dict[str, Any]
    publicada_en: datetime


@dataclass(frozen=True)
class Rechazo:
    indicador: str | None
    periodo_texto: str
    valor_texto: str | None
    motivo: str
    detalle: str
    ubicacion: dict[str, Any]
    periodo: date | None = None


@dataclass
class Validacion:
    registros: list[Registro] = field(default_factory=list)
    rechazos: list[Rechazo] = field(default_factory=list)
