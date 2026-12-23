"""Vuelve al original y comprueba que contiene la cifra cargada."""

import csv
import io
import json
import zipfile
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .almacen import Almacen
from .errores import ErrorIntegridad


class Original:
    """Un original abierto. Evita interpretar el mismo archivo una vez por cifra."""

    def __init__(self, contenido: bytes):
        self._contenido = contenido
        self._json: Any = None
        self._csv: dict[tuple[str, str], list[list[str]]] = {}

    def filas(self, ubicacion: dict[str, Any]) -> list[list[str]]:
        clave = (ubicacion["zip"], ubicacion["archivo"])
        if clave not in self._csv:
            externo = zipfile.ZipFile(io.BytesIO(self._contenido))
            interno = zipfile.ZipFile(io.BytesIO(externo.read(clave[0])))
            texto = interno.read(clave[1]).decode("utf-8-sig")
            self._csv[clave] = list(csv.reader(io.StringIO(texto, newline="")))
        return self._csv[clave]

    def nodo(self, ruta: list[Any]) -> Any:
        if self._json is None:
            self._json = json.loads(self._contenido, parse_float=Decimal)
        actual = self._json
        for paso in ruta:
            actual = actual[paso]
        return actual

    def valor(self, ubicacion: dict[str, Any]) -> str:
        if ubicacion["tipo"] == "json":
            return str(self.nodo(ubicacion["ruta"]))
        return self.filas(ubicacion)[ubicacion["fila"]][ubicacion["columna"]].strip()

    def fragmento(self, ubicacion: dict[str, Any]) -> str:
        """Texto alrededor del valor, para mostrarlo a una persona."""
        if ubicacion["tipo"] == "json":
            fila = self.nodo(ubicacion["ruta"][:-1])
            return "\n".join(
                f"{k}: {json.dumps(v, ensure_ascii=False, default=str)}" for k, v in fila.items()
            )
        filas = self.filas(ubicacion)
        elegidas = [filas[2], filas[6], filas[ubicacion["fila"]]]
        return "\n".join(",".join(f) for f in elegidas)


def describir(ubicacion: dict[str, Any]) -> str:
    """Posición en palabras. Las filas y columnas se cuentan desde 1, como en Excel."""
    if ubicacion["tipo"] == "json":
        return "JSON → " + " → ".join(str(p) for p in ubicacion["ruta"])
    return (
        f"{ubicacion['zip']} → {ubicacion['archivo'].split('/')[-1]} → "
        f"fila {ubicacion['fila'] + 1}, columna {ubicacion['columna'] + 1}"
    )


def comprobar_cifra(original: Original, cifra: dict[str, Any]) -> str | None:
    """Devuelve el problema, o None si el original contiene el valor."""
    try:
        encontrado = original.valor(cifra["ubicacion"])
        if Decimal(encontrado) != cifra["valor"]:
            return f"el original dice {encontrado} y la base {cifra['valor']}"
    except (KeyError, IndexError, TypeError, InvalidOperation, zipfile.BadZipFile) as e:
        return f"no se encontró la posición: {type(e).__name__}"
    return None


def verificar_todo(url: str, almacen: Almacen) -> dict[str, Any]:
    """Comprueba todas las cifras vigentes, abriendo cada original una sola vez."""
    por_archivo: dict[tuple[str, str], list[dict]] = defaultdict(list)
    with psycopg.connect(url) as cn, cn.cursor(row_factory=dict_row) as cur:
        for c in cur.execute(
            "SELECT indicador, periodo, valor, ubicacion, ruta, sha256 FROM analitica.trazabilidad"
        ):
            por_archivo[c["ruta"], c["sha256"]].append(c)
    comprobadas, fallos = 0, []
    for (ruta, sha), cifras in por_archivo.items():
        try:
            original = Original(almacen.leer(ruta, sha))
        except ErrorIntegridad as e:
            fallos += [
                {"indicador": c["indicador"], "periodo": str(c["periodo"]), "problema": str(e)}
                for c in cifras
            ]
            continue
        for c in cifras:
            problema = comprobar_cifra(original, c)
            if problema:
                fallos.append(
                    {
                        "indicador": c["indicador"],
                        "periodo": str(c["periodo"]),
                        "problema": problema,
                    }
                )
            else:
                comprobadas += 1
    return {"comprobadas": comprobadas, "fallos": fallos}
