from datetime import UTC, date, datetime

import pytest

from macro_ec.fuentes import banco_mundial, inec
from macro_ec.modelos import Candidato
from macro_ec.validacion import validar

HOY = date(2026, 12, 22)
PUBLICADA = datetime(2026, 12, 16, tzinfo=UTC)


def candidato(periodo="2024", valor="1.5", indicador="FP.CPI.TOTL.ZG", problema=None):
    return Candidato(indicador, periodo, valor, {"tipo": "json", "ruta": []}, PUBLICADA, problema)


@pytest.mark.parametrize(
    ("caso", "motivo"),
    [
        (candidato(valor=None), "valor_vacio"),
        (candidato(valor="  "), "valor_vacio"),
        (candidato(valor="n/d"), "valor_no_numerico"),
        (candidato(valor="NaN"), "valor_no_numerico"),
        (candidato(valor="1,5"), "valor_no_numerico"),
        (candidato(valor="500"), "fuera_de_rango"),
        (candidato(periodo="24"), "periodo_invalido"),
        (candidato(periodo="2024-13", indicador="IPC_VAR_ANUAL"), "periodo_invalido"),
        (candidato(periodo="2024", indicador="IPC_VAR_ANUAL"), "periodo_invalido"),
        (candidato(periodo="2030"), "periodo_futuro"),
        (candidato(indicador="X"), "indicador_desconocido"),
        (candidato(problema="falta un campo"), "esquema_invalido"),
    ],
)
def test_cada_defecto_tiene_su_motivo(caso, motivo):
    v = validar([caso], HOY)
    assert not v.registros
    assert [r.motivo for r in v.rechazos] == [motivo]
    assert v.rechazos[0].valor_texto == caso.valor_texto  # se guarda lo que llegó, sin corregir


def test_un_rechazo_no_afecta_a_los_demas():
    v = validar([candidato("2023"), candidato("2024", "500")], HOY)
    assert [r.periodo for r in v.registros] == [date(2023, 1, 1)]
    assert len(v.rechazos) == 1


def test_duplicado_igual_conserva_uno():
    v = validar([candidato(), candidato()], HOY)
    assert len(v.registros) == 1
    assert [r.motivo for r in v.rechazos] == ["duplicado"]


def test_duplicado_contradictorio_no_elige():
    v = validar([candidato(valor="1"), candidato(valor="2")], HOY)
    assert not v.registros
    assert [r.motivo for r in v.rechazos] == ["duplicado_contradictorio"] * 2


def test_los_datos_reales_pasan(datos):
    v = validar(banco_mundial.leer_vigente(datos("bm_inflacion.json"), "FP.CPI.TOTL.ZG"), HOY)
    assert {r.motivo for r in v.rechazos} <= {"valor_vacio"}
    assert len(v.registros) > 50
    v = validar(inec.leer_series(datos("inec_ipc_2026_11.zip"), PUBLICADA), HOY)
    assert not v.rechazos
    assert len(v.registros) == 695 + 694 + 683
