"""INEC: series históricas del IPC nacional, en un ZIP con otros ZIP de archivos CSV."""

import csv
import io
import re
import zipfile
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

from ..errores import ErrorFormato
from ..modelos import Candidato

RECURSO = "ipc_series_csv"
MESES = [
    "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
    "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
]  # fmt: skip
BASE = "BASE JULIO 2025 - JUNIO 2026 = 100"
# Título del cuadro -> (indicador, unidad que debe declarar)
CUADROS = {
    "SERIE HISTÓRICA DEL IPC NACIONAL GENERAL": ("IPC_NACIONAL_JUL25_JUN26", "(Número)"),
    "SERIE HISTÓRICA DE LA VARIACIÓN MENSUAL DEL IPC NACIONAL GENERAL": (
        "IPC_VAR_MENSUAL", "(Porcentaje)",
    ),
    "SERIE HISTÓRICA DE LA VARIACIÓN ANUAL DEL IPC NACIONAL GENERAL": (
        "IPC_VAR_ANUAL", "(Porcentaje)",
    ),
}  # fmt: skip
FILA_ENCABEZADO = 6
# Filas que el INEC calcula o usa como pie. No son observaciones.
PIE = ("Promedio", "Nota", "Fuente", "Elaboración")
DESCOMPRIMIDO_MAXIMO = 100 * 1024 * 1024
_ENLACE = re.compile(r'href="([^"]+/Tabulados_y_series_historicas_CSV\.zip)"', re.I)
_RANGO = re.compile(r"SEGÚN MESES, ([A-ZÁÉÍÓÚ]+) (\d{4}) - ([A-ZÁÉÍÓÚ]+) (\d{4})")


def buscar_enlace(pagina: bytes, url_pagina: str) -> str:
    """El nombre de la carpeta cambia cada mes, así que el enlace se lee de la página."""
    enlaces = {urljoin(url_pagina, e) for e in _ENLACE.findall(pagina.decode("utf-8", "replace"))}
    if len(enlaces) != 1:
        raise ErrorFormato(f"Se esperaba un enlace al ZIP de series y hay {len(enlaces)}")
    enlace = enlaces.pop()
    if urlsplit(enlace).netloc != urlsplit(url_pagina).netloc:
        raise ErrorFormato(f"El enlace apunta a otro sitio: {enlace}")
    return enlace


def fecha_publicacion(last_modified: str | None) -> datetime:
    try:
        return parsedate_to_datetime(last_modified).astimezone(UTC)
    except (TypeError, ValueError) as e:
        raise ErrorFormato("El archivo del INEC llegó sin fecha Last-Modified") from e


def abrir_zip(contenido: bytes) -> zipfile.ZipFile:
    try:
        z = zipfile.ZipFile(io.BytesIO(contenido))
    except zipfile.BadZipFile as e:
        raise ErrorFormato("El archivo del INEC no es un ZIP válido") from e
    if sum(i.file_size for i in z.infolist()) > DESCOMPRIMIDO_MAXIMO:
        raise ErrorFormato("El ZIP del INEC es demasiado grande al descomprimir")
    return z


def filas_csv(contenido: bytes) -> list[list[str]]:
    try:
        return list(csv.reader(io.StringIO(contenido.decode("utf-8-sig"), newline="")))
    except UnicodeDecodeError as e:
        raise ErrorFormato("Un CSV del INEC no está en UTF-8") from e


def _celda(filas: list[list[str]], fila: int, columna: int = 0) -> str:
    try:
        return filas[fila][columna].strip()
    except IndexError:
        return ""


def _mes(texto: str) -> int:
    try:
        return MESES.index(texto.capitalize()) + 1
    except ValueError as e:
        raise ErrorFormato(f"Mes desconocido en el título: {texto}") from e


def leer_series(contenido: bytes, publicada_en: datetime) -> list[Candidato]:
    externo = abrir_zip(contenido)
    internos = [n for n in externo.namelist() if re.search(r"DECON_01_\w*general\w*\.zip$", n)]
    if len(internos) != 1:
        raise ErrorFormato(f"No se encontró el ZIP de series generales entre {externo.namelist()}")
    interno = abrir_zip(externo.read(internos[0]))

    candidatos: list[Candidato] = []
    vistos = set()
    for nombre in interno.namelist():
        if not nombre.lower().endswith(".csv"):
            continue
        filas = filas_csv(interno.read(nombre))
        titulo = _celda(filas, 2)
        cuadro = CUADROS.get(titulo.split(" SEGÚN MESES")[0])
        if cuadro is None or not _celda(filas, 0).startswith("CUADRO"):
            continue  # índice de contenidos y variación acumulada: no se cargan
        indicador, unidad = cuadro
        vistos.add(indicador)
        candidatos += _leer_cuadro(filas, indicador, unidad, titulo, publicada_en, {
            "tipo": "csv_en_zip", "zip": internos[0], "archivo": nombre,
        })  # fmt: skip
    faltan = {i for i, _ in CUADROS.values()} - vistos
    if faltan:
        raise ErrorFormato(f"Faltan cuadros en el archivo del INEC: {sorted(faltan)}")
    return candidatos


def _leer_cuadro(filas, indicador, unidad, titulo, publicada_en, origen) -> list[Candidato]:
    if BASE not in _celda(filas, 1):
        raise ErrorFormato(f"{indicador}: cambió la base del índice: {_celda(filas, 1)!r}")
    if _celda(filas, 4) != unidad:
        raise ErrorFormato(f"{indicador}: se esperaba la unidad {unidad}, no {_celda(filas, 4)!r}")
    encabezado = [_celda(filas, FILA_ENCABEZADO, c) for c in range(13)]
    if encabezado != ["Periodo", *MESES]:
        raise ErrorFormato(f"{indicador}: cambiaron las columnas: {encabezado}")
    rango = _RANGO.search(titulo)
    if not rango:
        raise ErrorFormato(f"{indicador}: el título no declara el período: {titulo!r}")
    inicio = (int(rango[2]), _mes(rango[1]))
    fin = (int(rango[4]), _mes(rango[3]))

    candidatos, meses_leidos = [], set()
    for n, fila in enumerate(filas[FILA_ENCABEZADO + 1 :], start=FILA_ENCABEZADO + 1):
        etiqueta = _celda(filas, n)
        if not any(c.strip() for c in fila) or etiqueta.startswith(PIE):
            continue
        if not re.fullmatch(r"\d{4}", etiqueta):
            candidatos.append(
                Candidato(
                    indicador, etiqueta, None, {**origen, "fila": n, "columna": 0}, publicada_en,
                    "Fila que no es un año ni un pie conocido",
                )
            )  # fmt: skip
            continue
        for mes in range(1, 13):
            texto = _celda(filas, n, mes) or None
            clave = (int(etiqueta), mes)
            dentro = inicio <= clave <= fin
            if texto is None and not dentro:
                continue  # el título avisa que ese mes todavía no existe
            meses_leidos.add(clave)
            candidatos.append(
                Candidato(
                    indicador, f"{etiqueta}-{mes:02d}", texto,
                    {**origen, "fila": n, "columna": mes}, publicada_en,
                    None if dentro else "Mes fuera del período que declara el título",
                )
            )  # fmt: skip
    esperados = (fin[0] - inicio[0]) * 12 + fin[1] - inicio[1] + 1
    dentro_leidos = sum(inicio <= c <= fin for c in meses_leidos)
    if dentro_leidos != esperados:
        raise ErrorFormato(
            f"{indicador}: hay {dentro_leidos} meses y el título anuncia {esperados}"
        )
    return candidatos
