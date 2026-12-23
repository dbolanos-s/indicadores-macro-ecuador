"""Fuentes e indicadores que carga el pipeline.

Los rangos son límites de plausibilidad: detectan un cambio de unidad o una columna
corrida. No dicen si una cifra es correcta.
"""

from dataclasses import dataclass
from decimal import Decimal

BANCO_MUNDIAL = "banco_mundial"
INEC = "inec"


@dataclass(frozen=True)
class Fuente:
    codigo: str
    nombre: str
    url: str
    licencia: str
    atribucion: str


@dataclass(frozen=True)
class Indicador:
    codigo: str
    fuente: str
    nombre: str
    unidad: str
    frecuencia: str  # "anual" o "mensual"
    minimo: Decimal
    maximo: Decimal
    descripcion: str


FUENTES = {
    f.codigo: f
    for f in (
        Fuente(
            BANCO_MUNDIAL,
            "Banco Mundial",
            "https://data.worldbank.org/country/ecuador",
            "CC BY 4.0",
            "The World Bank: World Development Indicators",
        ),
        Fuente(
            INEC,
            "INEC",
            "https://www.ecuadorencifras.gob.ec/indice-de-precios-al-consumidor-ipc/",
            "CC BY 4.0",
            "Instituto Nacional de Estadística y Censos (INEC): Índice de Precios al Consumidor",
        ),
    )
}


def _ind(codigo, fuente, nombre, unidad, frecuencia, minimo, maximo, descripcion):
    return Indicador(
        codigo, fuente, nombre, unidad, frecuencia, Decimal(minimo), Decimal(maximo), descripcion
    )


INDICADORES = {
    i.codigo: i
    for i in (
        _ind(
            "FP.CPI.TOTL.ZG",
            BANCO_MUNDIAL,
            "Inflación anual promedio",
            "%",
            "anual",
            "-20",
            "200",
            "Variación anual del índice de precios al consumidor.",
        ),
        _ind(
            "NY.GDP.MKTP.CD",
            BANCO_MUNDIAL,
            "PIB a precios corrientes",
            "USD",
            "anual",
            "100000000",
            "1000000000000",
            "Producto interno bruto en dólares corrientes.",
        ),
        _ind(
            "NY.GDP.MKTP.KD.ZG",
            BANCO_MUNDIAL,
            "Crecimiento del PIB",
            "%",
            "anual",
            "-30",
            "30",
            "Variación anual del PIB a precios constantes.",
        ),
        _ind(
            "SL.UEM.TOTL.ZS",
            BANCO_MUNDIAL,
            "Desempleo",
            "% de la población activa",
            "anual",
            "0",
            "50",
            "Estimación modelada de la OIT. No es la tasa oficial del INEC.",
        ),
        _ind(
            "IPC_NACIONAL_JUL25_JUN26",
            INEC,
            "IPC nacional",
            "índice, jul 2025 – jun 2026 = 100",
            "mensual",
            "0",
            "300",
            "Índice de precios al consumidor. La base forma parte del código.",
        ),
        _ind(
            "IPC_VAR_MENSUAL",
            INEC,
            "Inflación mensual",
            "%",
            "mensual",
            "-15",
            "30",
            "Variación del IPC frente al mes anterior.",
        ),
        _ind(
            "IPC_VAR_ANUAL",
            INEC,
            "Inflación anual",
            "%",
            "mensual",
            "-15",
            "150",
            "Variación del IPC frente al mismo mes del año anterior.",
        ),
    )
}


def indicadores_de(fuente: str) -> list[str]:
    return [i.codigo for i in INDICADORES.values() if i.fuente == fuente]
