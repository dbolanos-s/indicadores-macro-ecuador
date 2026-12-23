import json
from decimal import Decimal

import pytest

from macro_ec.errores import ErrorFormato
from macro_ec.fuentes import banco_mundial as bm

INFLACION = "FP.CPI.TOTL.ZG"


def test_lee_la_respuesta_real_sin_perder_decimales(datos):
    cuerpo = datos("bm_inflacion.json")
    candidatos = bm.leer_vigente(cuerpo, INFLACION)
    c = next(c for c in candidatos if c.periodo_texto == "2023")
    assert c.valor_texto == "2.21568764237058"
    # La ubicación apunta al mismo valor dentro del original.
    nodo = json.loads(cuerpo, parse_float=Decimal)
    for paso in c.ubicacion["ruta"]:
        nodo = nodo[paso]
    assert str(nodo) == c.valor_texto


@pytest.mark.parametrize(
    "cuerpo",
    [
        b"<html>mantenimiento</html>",
        b'[{"message":[{"id":"120","key":"Invalid value"}]}]',
        b'[{"page":1,"pages":1,"total":0,"lastupdated":"2026-12-16"},null]',
        b'{"datos":[]}',
    ],
    ids=["html", "mensaje_de_error", "sin_filas", "otra_estructura"],
)
def test_rechaza_una_respuesta_con_otra_forma(cuerpo):
    with pytest.raises(ErrorFormato):
        bm.leer_vigente(cuerpo, INFLACION)


def test_campo_renombrado_detiene_la_carga(datos):
    cuerpo = datos("bm_inflacion.json").replace(b'"value":', b'"valor":')
    with pytest.raises(ErrorFormato):
        bm.leer_vigente(cuerpo, INFLACION)


def test_no_acepta_una_pagina_incompleta(datos):
    respuesta = json.loads(datos("bm_inflacion.json"))
    respuesta[1].pop()
    with pytest.raises(ErrorFormato, match="incompleta"):
        bm.leer_vigente(json.dumps(respuesta).encode(), INFLACION)


def test_una_fila_de_otro_pais_se_marca_y_el_resto_continua(datos):
    respuesta = json.loads(datos("bm_inflacion.json"))
    respuesta[1][0]["countryiso3code"] = "PER"
    candidatos = bm.leer_vigente(json.dumps(respuesta).encode(), INFLACION)
    assert "PER" in candidatos[0].problema
    assert all(c.problema is None for c in candidatos[1:])


def test_historial_real_muestra_revisiones_del_pib_2020(datos):
    candidatos = bm.leer_historial(datos("bm_historial_pib.json"), "NY.GDP.MKTP.CD")
    serie = {
        f"{c.publicada_en:%Y%m}": c.valor_texto for c in candidatos if c.periodo_texto == "2020"
    }
    assert serie == {
        "202204": "98808010000",
        "202405": "99291124000",
        "202506": "95865472000",
        "202611": "95865473000",
    }


def test_versiones_desde_una_fecha(datos):
    versiones = bm.leer_versiones(datos("bm_versiones.json"), "202601")
    assert versiones == ["202601", "202602", "202604", "202607", "202610", "202611"]
