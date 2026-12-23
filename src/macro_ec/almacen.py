"""Copias originales en disco. Un archivo guardado no se modifica."""

import hashlib
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

from .errores import ErrorIntegridad


def huella(contenido: bytes) -> str:
    return hashlib.sha256(contenido).hexdigest()


class Almacen:
    def __init__(self, raiz: Path):
        self.raiz = Path(raiz)

    def guardar(
        self, fuente: str, recurso: str, contenido: bytes, cuando: datetime, extension: str
    ) -> tuple[str, str]:
        """Escribe el original y devuelve (ruta relativa, SHA-256)."""
        sha = huella(contenido)
        carpeta = self.raiz / fuente / re.sub(r"[^A-Za-z0-9._-]", "_", recurso)
        carpeta.mkdir(parents=True, exist_ok=True)
        # Si el contenido es idéntico a uno ya guardado, se reutiliza ese archivo.
        for existente in carpeta.glob(f"*_{sha[:16]}.{extension}"):
            if huella(existente.read_bytes()) == sha:
                return existente.relative_to(self.raiz).as_posix(), sha
        destino = carpeta / f"{cuando:%Y%m%dT%H%M%SZ}_{sha[:16]}.{extension}"
        # Se escribe aparte y se renombra: un corte no deja un original a medias.
        descriptor, temporal = tempfile.mkstemp(dir=carpeta, suffix=".tmp")
        with os.fdopen(descriptor, "wb") as f:
            f.write(contenido)
        os.chmod(temporal, 0o644)  # el tablero lo lee con otro usuario
        os.replace(temporal, destino)
        return destino.relative_to(self.raiz).as_posix(), sha

    def leer(self, ruta: str, sha: str) -> bytes:
        """Lee un original y comprueba que nadie lo cambió."""
        camino = (self.raiz / ruta).resolve()
        if not camino.is_relative_to(self.raiz.resolve()):
            raise ErrorIntegridad(f"Ruta fuera del almacén: {ruta}")
        if not camino.is_file():
            raise ErrorIntegridad(f"Falta el original {ruta}")
        contenido = camino.read_bytes()
        if huella(contenido) != sha:
            raise ErrorIntegridad(f"El original {ruta} no coincide con su huella")
        return contenido
