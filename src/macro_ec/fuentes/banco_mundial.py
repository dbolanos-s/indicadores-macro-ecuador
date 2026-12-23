"""Banco Mundial: valores vigentes (WDI) e historial de versiones (WDI Database Archives)."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from ..errores import ErrorFormato
from ..modelos import Candidato

PAIS = "ECU"


def url_vigente(api: str, indicador: str) -> str:
    return f"{api}/country/{PAIS}/indicator/{indicador}?format=json&per_page=1000"


def url_versiones(api: str) -> str:
    return f"{api}/sources/57/version?format=json&per_page=1000"


def url_historial(api: str, indicador: str, versiones: list[str]) -> str:
    return (
        f"{api}/sources/57/country/{PAIS}/series/{indicador}"
        f"/version/{';'.join(versiones)}/time/all?format=json&per_page=20000"
    )


def _json(cuerpo: bytes) -> Any:
    try:
        # Decimal conserva las cifras tal como las publica la fuente.
        return json.loads(cuerpo, parse_float=Decimal)
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ErrorFormato(f"La respuesta no es JSON válido: {e}") from e


def _texto(valor: Any) -> str | None:
    return None if valor is None else str(valor)


def _exigir_completa(paginacion: dict, filas: list) -> None:
    if int(paginacion.get("pages", 0)) > 1 or int(paginacion.get("total", -1)) != len(filas):
        raise ErrorFormato(
            f"Respuesta incompleta: {len(filas)} filas de {paginacion.get('total')} anunciadas"
        )


def leer_vigente(cuerpo: bytes, indicador: str) -> list[Candidato]:
    datos = _json(cuerpo)
    if isinstance(datos, list) and datos and isinstance(datos[0], dict) and "message" in datos[0]:
        raise ErrorFormato(f"El Banco Mundial devolvió un mensaje de error: {datos[0]['message']}")
    if not (
        isinstance(datos, list)
        and len(datos) == 2
        and isinstance(datos[0], dict)
        and isinstance(datos[1], list)
        and datos[1]
    ):
        raise ErrorFormato("Se esperaba una lista con paginación y filas")
    paginacion, filas = datos
    _exigir_completa(paginacion, filas)
    try:
        publicada = datetime.strptime(paginacion["lastupdated"], "%Y-%m-%d").replace(tzinfo=UTC)
    except (KeyError, TypeError, ValueError) as e:
        raise ErrorFormato("Falta la fecha de actualización (lastupdated)") from e

    candidatos = []
    for n, fila in enumerate(filas):
        problema = None
        if not isinstance(fila, dict) or not {"date", "value"} <= fila.keys():
            problema = "Faltan los campos date o value"
            fila = fila if isinstance(fila, dict) else {}
        elif fila.get("countryiso3code") != PAIS:
            problema = f"País inesperado: {fila.get('countryiso3code')!r}"
        elif (fila.get("indicator") or {}).get("id") != indicador:
            problema = f"Indicador inesperado: {(fila.get('indicator') or {}).get('id')!r}"
        candidatos.append(
            Candidato(
                indicador,
                str(fila.get("date", "")),
                _texto(fila.get("value")),
                {"tipo": "json", "ruta": [1, n, "value"]},
                publicada,
                problema,
            )
        )
    if all(c.problema for c in candidatos):
        raise ErrorFormato(f"Ninguna fila tiene el esquema esperado: {candidatos[0].problema}")
    return candidatos


def leer_versiones(cuerpo: bytes, desde: str) -> list[str]:
    datos = _json(cuerpo)
    try:
        variables = datos["source"][0]["concept"][0]["variable"]
        codigos = [v["id"] for v in variables]
        _exigir_completa(datos, codigos)
    except (KeyError, IndexError, TypeError) as e:
        raise ErrorFormato("No se reconoce la lista de versiones") from e
    return sorted(c for c in codigos if len(c) == 6 and c.isdigit() and c >= desde)


def leer_historial(cuerpo: bytes, indicador: str) -> list[Candidato]:
    """Lee todas las versiones. La fecha de publicación es aproximada: solo se conoce el mes.

    Los vacíos se omiten: en una versión antigua significan «todavía no publicado».
    """
    datos = _json(cuerpo)
    try:
        filas = datos["source"]["data"]
        _exigir_completa(datos, filas)
        candidatos = []
        for n, fila in enumerate(filas):
            if fila["value"] is None:
                continue
            ids = {v["concept"]: v["id"] for v in fila["variable"]}
            problema = None
            if ids["Country"] != PAIS or ids["Series"] != indicador:
                problema = f"Serie inesperada: {ids['Country']} {ids['Series']}"
            candidatos.append(
                Candidato(
                    indicador,
                    ids["Time"].removeprefix("YR"),
                    _texto(fila["value"]),
                    {"tipo": "json", "ruta": ["source", "data", n, "value"]},
                    datetime.strptime(ids["Version"], "%Y%m").replace(tzinfo=UTC),
                    problema,
                )
            )
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise ErrorFormato(f"No se reconoce el historial de versiones: {e!r}") from e
    return candidatos
