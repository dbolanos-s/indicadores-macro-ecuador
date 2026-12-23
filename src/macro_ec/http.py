"""Cliente HTTP prudente: se identifica, hace pausas y limita el tamaño.

No reintenta por su cuenta. De eso se encarga Airflow, para que cada intento quede registrado.
"""

import time
from dataclasses import dataclass
from datetime import UTC, datetime

import requests

from .errores import ErrorPermanente, FuenteNoDisponible

AGENTE = (
    "indicadores-macro-ecuador/0.1 (proyecto academico; "
    "+https://github.com/dbolanos-s/indicadores-macro-ecuador)"
)
TAMANO_MAXIMO = 30 * 1024 * 1024
TEMPORALES = {408, 425, 429, 500, 502, 503, 504}


@dataclass(frozen=True)
class Respuesta:
    url: str
    estado: int
    cuerpo: bytes
    consultada_en: datetime
    tipo: str = ""
    etag: str | None = None
    modificada: str | None = None


class Cliente:
    def __init__(self, pausa: float = 1.0, espera: float = 90.0):
        self.pausa = pausa
        self.espera = espera
        self._ultima = 0.0
        self._sesion = requests.Session()
        self._sesion.headers["User-Agent"] = AGENTE

    def obtener(
        self,
        url: str,
        etag: str | None = None,
        modificada: str | None = None,
        comprimir: bool = True,
    ) -> Respuesta:
        faltan = self.pausa - (time.monotonic() - self._ultima)
        if faltan > 0:
            time.sleep(faltan)
        # Apache añade «-gzip» al ETag cuando comprime y después no lo reconoce: respondería 200
        # siempre. Un ZIP ya está comprimido, así que se pide tal cual.
        cabeceras = {} if comprimir else {"Accept-Encoding": "identity"}
        if etag:
            cabeceras["If-None-Match"] = etag
        if modificada:
            cabeceras["If-Modified-Since"] = modificada
        ahora = datetime.now(UTC)
        try:
            with self._sesion.get(
                url, headers=cabeceras, timeout=(10, self.espera), stream=True
            ) as r:
                if r.status_code in TEMPORALES:
                    raise FuenteNoDisponible(f"{url} respondió {r.status_code}")
                if r.status_code not in (200, 304):
                    raise ErrorPermanente(f"{url} respondió {r.status_code}")
                partes, total = [], 0
                for parte in r.iter_content(65536):
                    total += len(parte)
                    if total > TAMANO_MAXIMO:
                        raise ErrorPermanente(f"{url} supera {TAMANO_MAXIMO} bytes")
                    partes.append(parte)
                return Respuesta(
                    url=r.url,
                    estado=r.status_code,
                    cuerpo=b"".join(partes),
                    consultada_en=ahora,
                    tipo=r.headers.get("Content-Type", ""),
                    etag=r.headers.get("ETag"),
                    modificada=r.headers.get("Last-Modified"),
                )
        except requests.RequestException as e:
            raise FuenteNoDisponible(f"{url} no respondió: {type(e).__name__}: {e}") from e
        finally:
            self._ultima = time.monotonic()
