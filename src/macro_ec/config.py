"""Configuración leída de variables de entorno."""

import os
from dataclasses import dataclass, field
from pathlib import Path


def _entorno(nombre: str, defecto: str) -> str:
    # Una variable vacía en .env equivale a no definirla.
    return os.environ.get(nombre) or defecto


@dataclass(frozen=True)
class Config:
    database_url: str = field(default_factory=lambda: _entorno("DATABASE_URL", ""), repr=False)
    ruta_crudo: Path = field(default_factory=lambda: Path(_entorno("RUTA_CRUDO", "datos/crudo")))
    bm_api: str = field(
        default_factory=lambda: _entorno("BM_API", "https://api.worldbank.org/v2").rstrip("/")
    )
    inec_pagina: str = field(
        default_factory=lambda: _entorno(
            "INEC_PAGINA",
            "https://www.ecuadorencifras.gob.ec/indice-de-precios-al-consumidor-ipc/",
        )
    )
    # Primera versión histórica del Banco Mundial que se carga (AAAAMM).
    bm_historial_desde: str = field(
        default_factory=lambda: _entorno("BM_HISTORIAL_DESDE", "201501")
    )
    pausa_segundos: float = field(default_factory=lambda: float(_entorno("PAUSA_SEGUNDOS", "1")))
    espera_segundos: float = field(default_factory=lambda: float(_entorno("ESPERA_SEGUNDOS", "90")))
    alerta_webhook: str = field(
        default_factory=lambda: _entorno("ALERTA_WEBHOOK_URL", ""), repr=False
    )
