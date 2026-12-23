"""Validación por registro. Nada se corrige: lo inválido se aparta con su motivo."""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from .catalogo import INDICADORES
from .modelos import Candidato, Rechazo, Registro, Validacion

MOTIVOS = {
    "esquema_invalido": "La fila no tiene los campos o la forma esperada",
    "indicador_desconocido": "El indicador no está en el catálogo",
    "periodo_invalido": "El período no se puede interpretar",
    "periodo_futuro": "El período todavía no ocurre",
    "valor_vacio": "La fuente no publica un valor",
    "valor_retirado": "La fuente dejó en blanco un valor que antes publicaba",
    "valor_no_numerico": "El valor no es un número",
    "fuera_de_rango": "El valor está fuera del rango plausible",
    "duplicado": "El período se repite con el mismo valor",
    "duplicado_contradictorio": "El período se repite con valores distintos",
}


def leer_periodo(texto: str, frecuencia: str) -> date | None:
    """Los períodos se guardan como el primer día del año o del mes."""
    patron = r"(\d{4})" if frecuencia == "anual" else r"(\d{4})-(\d{2})"
    m = re.fullmatch(patron, texto)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]) if m.lastindex == 2 else 1, 1)
    except ValueError:
        return None


def validar(candidatos: list[Candidato], hoy: date | None = None) -> Validacion:
    hoy = hoy or date.today()
    salida = Validacion()
    vistos: dict[tuple, list[Registro]] = defaultdict(list)

    def rechazar(c: Candidato, motivo: str, detalle: str = "", periodo: date | None = None):
        salida.rechazos.append(
            Rechazo(
                c.indicador, c.periodo_texto, c.valor_texto, motivo,
                detalle or MOTIVOS[motivo], c.ubicacion, periodo,
            )
        )  # fmt: skip

    for c in candidatos:
        ind = INDICADORES.get(c.indicador)
        if c.problema:
            rechazar(c, "esquema_invalido", c.problema)
            continue
        if ind is None:
            rechazar(c, "indicador_desconocido", f"Código {c.indicador!r}")
            continue
        periodo = leer_periodo(c.periodo_texto, ind.frecuencia)
        if periodo is None:
            rechazar(
                c, "periodo_invalido", f"{c.periodo_texto!r} no es un período {ind.frecuencia}"
            )
            continue
        if periodo > hoy:
            rechazar(c, "periodo_futuro", periodo=periodo)
            continue
        if c.valor_texto is None or not c.valor_texto.strip():
            rechazar(c, "valor_vacio", periodo=periodo)
            continue
        try:
            valor = Decimal(c.valor_texto)
            if not valor.is_finite():
                raise InvalidOperation
        except InvalidOperation:
            rechazar(c, "valor_no_numerico", f"{c.valor_texto!r} no es un número", periodo)
            continue
        if not ind.minimo <= valor <= ind.maximo:
            rechazar(
                c,
                "fuera_de_rango",
                f"{c.valor_texto} no está entre {ind.minimo} y {ind.maximo} ({ind.unidad})",
                periodo,
            )
            continue
        vistos[c.indicador, periodo, c.publicada_en].append(
            Registro(c.indicador, periodo, valor, c.valor_texto, c.ubicacion, c.publicada_en)
        )

    for (indicador, periodo, publicada), grupo in vistos.items():
        contradictorio = len({r.valor for r in grupo}) > 1
        # Si los valores se contradicen no se elige uno: se apartan todos.
        if not contradictorio:
            salida.registros.append(grupo[0])
        for r in grupo if contradictorio else grupo[1:]:
            anual = INDICADORES[indicador].frecuencia == "anual"
            texto = periodo.strftime("%Y" if anual else "%Y-%m")
            rechazar(
                Candidato(indicador, texto, r.valor_texto, r.ubicacion, publicada),
                "duplicado_contradictorio" if contradictorio else "duplicado",
                periodo=periodo,
            )
    return salida
