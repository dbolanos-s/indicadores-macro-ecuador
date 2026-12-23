"""Pruebas de extremo a extremo con PostgreSQL y un servidor HTTP local."""

import json
from datetime import UTC, date, datetime

import psycopg
import psycopg.sql
import pytest

from macro_ec import bd, cli
from macro_ec.alertas import alertar
from macro_ec.config import Config
from macro_ec.errores import ErrorFormato, ErrorIntegridad, FuenteNoDisponible
from macro_ec.flujo import Flujo

pytestmark = pytest.mark.bd
INFLACION = "FP.CPI.TOTL.ZG"
SERIES = {"NY.GDP.MKTP.CD": 1e11, "NY.GDP.MKTP.KD.ZG": 2.5, "SL.UEM.TOTL.ZS": 3.5}
RUTA_ZIP = "/docs/2026/noviembre/Tabulados_y_series_historicas_CSV.zip"


def respuesta_bm(indicador: str, valores: dict, publicada="2026-12-16") -> bytes:
    filas = [
        {"indicator": {"id": indicador}, "countryiso3code": "ECU", "date": a, "value": v}
        for a, v in valores.items()
    ]
    return json.dumps(
        [{"page": 1, "pages": 1, "total": len(filas), "lastupdated": publicada}, filas]
    ).encode()


@pytest.fixture
def cn(url_bd):
    with psycopg.connect(url_bd, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS operacion, preparacion, nucleo, analitica CASCADE")
        c.execute("DROP TABLE IF EXISTS public.migracion")
        bd.migrar(c)
        yield c


@pytest.fixture
def fuentes(servidor, datos):
    """Las dos fuentes funcionando, con respuestas reales de inflación y del INEC."""

    def indicador(codigo, cuerpo):
        servidor.rutas[f"/v2/country/ECU/indicator/{codigo}"] = (200, cuerpo, {})

    servidor.indicador = indicador
    indicador(INFLACION, datos("bm_inflacion.json"))
    for codigo, valor in SERIES.items():
        indicador(codigo, respuesta_bm(codigo, {"2023": valor, "2024": valor}))
    servidor.rutas["/ipc/"] = (200, f'<a href="{RUTA_ZIP}">CSV</a>'.encode(), {})
    servidor.rutas[RUTA_ZIP] = (
        200,
        datos("inec_ipc_2026_11.zip"),
        {"ETag": '"nov"', "Last-Modified": "Sun, 13 Dec 2026 13:35:39 GMT"},
    )
    return servidor


@pytest.fixture
def flujo(cn, fuentes, url_bd, tmp_path):
    return Flujo(
        Config(
            database_url=url_bd,
            ruta_crudo=tmp_path,
            bm_api=fuentes.url + "/v2",
            inec_pagina=fuentes.url + "/ipc/",
            pausa_segundos=0,
            espera_segundos=5,
        )
    )


def contar(cn, tabla):
    return cn.execute(psycopg.sql.SQL("SELECT count(*) FROM {}").format(tabla)).fetchone()[0]


def foto(cn):
    tablas = [
        ("nucleo", "observacion"),
        ("nucleo", "version_observacion"),
        ("operacion", "rechazo"),
    ]
    return {t: contar(cn, psycopg.sql.Identifier(*t)) for t in tablas}


def cargar_inflacion(flujo, fuentes, clave, valores, publicada):
    fuentes.indicador(INFLACION, respuesta_bm(INFLACION, valores, publicada))
    e = flujo.abrir(clave, "prueba")
    q = flujo.extraer_banco_mundial(e, INFLACION)
    flujo.validar(q)
    return e, q, flujo.cargar(q)


def test_dos_ejecuciones_no_duplican(flujo, cn, fuentes):
    primera = flujo.ejecutar("uno")
    antes = foto(cn)
    segunda = flujo.ejecutar("dos")

    assert primera["estado"] == segunda["estado"] == "correcta"
    assert primera["nuevas"] == antes["nucleo", "observacion"] > 2000
    assert foto(cn) == antes
    assert (segunda["nuevas"], segunda["revisadas"], segunda["versiones"]) == (0, 0, 0)
    assert segunda["sin_cambio"] == primera["nuevas"]
    # La segunda vez el ZIP no se descarga: el servidor responde 304.
    assert [
        x for (x,) in cn.execute(
            "SELECT estado_http FROM operacion.consulta WHERE fuente = 'inec' ORDER BY id"
        )
    ] == [200, 304]  # fmt: skip


def test_repetir_una_tarea_no_cambia_el_resultado(flujo, cn):
    e = flujo.abrir("x", "prueba")
    assert flujo.abrir("x", "prueba") == e
    q = flujo.extraer_inec(e)
    flujo.validar(q)
    flujo.validar(q)
    flujo.cargar(q)
    antes = foto(cn)
    # Airflow puede repetir validar y cargar si el proceso muere antes de confirmar.
    flujo.validar(q)
    assert flujo.cargar(q)["nuevas"] == 0
    assert foto(cn) == antes


def test_fuente_caida_no_impide_cargar_la_otra(flujo, cn, fuentes):
    for ruta in list(fuentes.rutas):
        if ruta.startswith("/v2"):
            fuentes.rutas[ruta] = (503, b"", {})
    r = flujo.ejecutar("caida")
    assert r["estado"] == "parcial"
    assert list(r["errores"]) == ["banco_mundial"]
    assert {f for (f,) in cn.execute("SELECT DISTINCT fuente FROM nucleo.observacion")} == {"inec"}
    estado, resumen = cn.execute("SELECT estado, resumen FROM operacion.ejecucion").fetchone()
    assert estado == "parcial"
    assert resumen["fuentes_fallidas"] == ["banco_mundial"]


def test_fuente_caida_conserva_los_datos_anteriores(flujo, cn, fuentes):
    flujo.ejecutar("bien")
    antes = foto(cn)
    fuentes.rutas.clear()
    assert flujo.ejecutar("mal")["estado"] == "fallida"
    assert foto(cn) == antes


def test_el_error_temporal_llega_a_airflow_para_reintentar(flujo, fuentes):
    fuentes.rutas[f"/v2/country/ECU/indicator/{INFLACION}"] = (503, b"", {})
    with pytest.raises(FuenteNoDisponible):
        flujo.extraer_banco_mundial(flujo.abrir("x", "prueba"), INFLACION)


def test_cambio_de_formato_guarda_la_evidencia_y_no_carga(flujo, cn, fuentes, datos):
    fuentes.indicador(INFLACION, datos("bm_inflacion.json").replace(b'"value":', b'"valor":'))
    q = flujo.extraer_banco_mundial(flujo.abrir("x", "prueba"), INFLACION)
    with pytest.raises(ErrorFormato):
        flujo.validar(q)
    assert contar(cn, psycopg.sql.Identifier("nucleo", "observacion")) == 0
    ruta, sha = cn.execute("SELECT ruta, sha256 FROM operacion.consulta").fetchone()
    assert b'"valor":' in flujo.almacen.leer(ruta, sha)


def test_revision_conserva_ambos_valores_y_avisa(flujo, cn, fuentes):
    cargar_inflacion(flujo, fuentes, "a", {"2024": 1.5, "2023": 2.2}, "2026-07-01")
    e, _, carga = cargar_inflacion(flujo, fuentes, "b", {"2024": 1.8, "2023": 2.2}, "2026-10-01")
    assert (carga["nuevas"], carga["revisadas"], carga["sin_cambio"]) == (0, 1, 1)
    assert cn.execute(
        "SELECT valor_anterior::float, valor::float, publicada_en::date FROM analitica.revisiones"
    ).fetchall() == [(1.5, 1.8, date(2026, 10, 1))]
    mensajes = flujo.comprobar(e, [carga])["mensajes"]
    assert any("1.5 por 1.8" in m for m in mensajes)


def test_el_ruido_decimal_no_es_una_revision(flujo, cn, fuentes):
    cargar_inflacion(flujo, fuentes, "a", {"2023": 2.21568764237058}, "2026-07-01")
    _, _, carga = cargar_inflacion(flujo, fuentes, "b", {"2023": 2.21568764237062}, "2026-10-01")
    assert carga["revisadas"] == carga["versiones"] == 0
    # El valor vigente sí es el último, para que coincida con su original.
    assert cn.execute("SELECT valor_texto FROM nucleo.observacion").fetchone() == (
        "2.21568764237062",
    )


def test_una_respuesta_antigua_no_pisa_a_la_nueva(flujo, cn, fuentes):
    cargar_inflacion(flujo, fuentes, "nueva", {"2024": 1.8}, "2026-10-01")
    cargar_inflacion(flujo, fuentes, "vieja", {"2024": 1.5}, "2026-07-01")
    assert cn.execute("SELECT valor::float FROM nucleo.observacion").fetchone() == (1.8,)
    # La versión antigua aparece en su lugar dentro del historial.
    assert cn.execute(
        "SELECT version, valor::float FROM analitica.versiones ORDER BY version"
    ).fetchall() == [(1, 1.5), (2, 1.8)]


@pytest.mark.parametrize("vigente_primero", [True, False])
def test_historial_real_y_valor_vigente_en_cualquier_orden(
    flujo, cn, fuentes, datos, vigente_primero
):
    pib = "NY.GDP.MKTP.CD"
    fuentes.indicador(pib, respuesta_bm(pib, {"2020": 95865473000}))
    fuentes.rutas["/v2/sources/57/version"] = (200, datos("bm_versiones.json"), {})
    versiones = json.loads(datos("bm_versiones.json"))["source"][0]["concept"][0]["variable"]
    q = ";".join(v["id"] for v in versiones if v["id"] >= "202611")
    fuentes.rutas[f"/v2/sources/57/country/ECU/series/{pib}/version/{q}/time/all"] = (
        200, datos("bm_historial_pib.json"), {},
    )  # fmt: skip
    object.__setattr__(flujo.config, "bm_historial_desde", "202611")
    pasos = [flujo.extraer_banco_mundial, flujo.extraer_historial_banco_mundial]
    e = flujo.abrir("x", "prueba")
    for paso in pasos if vigente_primero else reversed(pasos):
        for _ in range(2):  # repetir la carga tampoco añade versiones
            consulta = paso(e, pib)
            flujo.validar(consulta)
            flujo.cargar(consulta)
    assert cn.execute(
        "SELECT valor::bigint, publicada_en::date FROM analitica.versiones"
        " WHERE periodo = '2020-01-01' ORDER BY version"
    ).fetchall() == [
        (98808010000, date(2022, 4, 1)),
        (99291124000, date(2024, 5, 1)),
        (95865472000, date(2025, 6, 1)),
        (95865473000, date(2026, 11, 1)),
    ]


def test_rechazos_guardan_motivo_y_no_se_repiten(flujo, cn, fuentes):
    for clave in ("a", "b"):
        cargar_inflacion(
            flujo, fuentes, clave, {"2024": 1.5, "2023": 900, "2022": None}, "2026-10-01"
        )
    filas = cn.execute(
        "SELECT periodo_texto, valor_texto, motivo FROM operacion.rechazo ORDER BY 1"
    ).fetchall()
    assert filas == [("2022", None, "valor_vacio"), ("2023", "900", "fuera_de_rango")]
    primera, ultima = cn.execute(
        "SELECT primera_consulta, ultima_consulta FROM operacion.rechazo LIMIT 1"
    ).fetchone()
    assert primera < ultima


def test_valor_retirado_se_conserva_y_se_registra(flujo, cn, fuentes):
    cargar_inflacion(flujo, fuentes, "a", {"2024": 1.5, "2023": 2.2}, "2026-07-01")
    cargar_inflacion(flujo, fuentes, "b", {"2024": None, "2023": 2.2}, "2026-10-01")
    assert cn.execute("SELECT motivo FROM operacion.rechazo").fetchall() == [("valor_retirado",)]
    assert cn.execute(
        "SELECT valor::float FROM nucleo.observacion WHERE periodo = '2024-01-01'"
    ).fetchone() == (1.5,)


def test_la_comprobacion_detecta_un_original_alterado(flujo, cn, tmp_path):
    e = flujo.abrir("x", "prueba")
    q = flujo.extraer_banco_mundial(e, INFLACION)
    flujo.validar(q)
    carga = flujo.cargar(q)
    r = flujo.comprobar(e, [carga])
    assert r["cifras_comprobadas"] == carga["nuevas"]
    ruta = cn.execute("SELECT ruta FROM operacion.consulta").fetchone()[0]
    (tmp_path / ruta).write_bytes(b"[]")
    with pytest.raises(ErrorIntegridad):
        flujo.comprobar(e, [carga])


def test_la_comprobacion_detecta_una_cifra_alterada(flujo, cn):
    e = flujo.abrir("x", "prueba")
    q = flujo.extraer_banco_mundial(e, INFLACION)
    flujo.validar(q)
    carga = flujo.cargar(q)
    cn.execute("UPDATE nucleo.observacion SET valor = 0 WHERE periodo = '2023-01-01'")
    with pytest.raises(ErrorIntegridad, match=r"2\.21568764237058"):
        flujo.comprobar(e, [carga])


def test_alerta_se_guarda_y_se_envia(cn, servidor, url_bd):
    config = Config(database_url=url_bd, alerta_webhook=servidor.url + "/aviso")
    alertar(config, "error", "fallo_tarea", "se cayó", "run-1")
    assert json.loads(servidor.recibido[0])["tipo"] == "fallo_tarea"
    servidor.cerrar()
    alertar(config, "error", "fallo_tarea", "webhook caído", "run-2")
    assert cn.execute("SELECT mensaje, enviada FROM operacion.alerta ORDER BY id").fetchall() == [
        ("se cayó", True),
        ("webhook caído", False),
    ]


def test_el_contraste_entre_fuentes_coincide(flujo, cn):
    flujo.ejecutar("uno")
    filas = cn.execute(
        "SELECT anio, inec_pct::float, banco_mundial_pct::float FROM analitica.contraste_inflacion"
        " WHERE anio BETWEEN 2022 AND 2025"
    ).fetchall()
    assert len(filas) == 4
    for _, inec, bm in filas:
        assert inec == pytest.approx(bm, abs=0.05)


def test_trazar_desde_la_linea_de_comandos(flujo, url_bd, tmp_path, monkeypatch, capsys):
    flujo.ejecutar("uno")
    monkeypatch.setenv("DATABASE_URL", url_bd)
    monkeypatch.setenv("RUTA_CRUDO", str(tmp_path))
    assert cli.main(["trazar", "IPC_VAR_ANUAL", "2026-11"]) == 0
    salida = capsys.readouterr().out
    assert "2.00134503089527" in salida
    assert "el original contiene el mismo valor" in salida


def test_consultada_en_queda_registrada(flujo, cn):
    antes = datetime.now(UTC)
    flujo.extraer_banco_mundial(flujo.abrir("x", "prueba"), INFLACION)
    assert cn.execute("SELECT consultada_en FROM operacion.consulta").fetchone()[0] >= antes


def test_el_tablero_muestra_el_origen(flujo, url_bd, tmp_path, monkeypatch):
    prueba = pytest.importorskip("streamlit.testing.v1")
    flujo.ejecutar("uno")
    monkeypatch.setenv("LECTOR_DATABASE_URL", url_bd)
    monkeypatch.setenv("RUTA_CRUDO", str(tmp_path))
    app = prueba.AppTest.from_file("../tablero/app.py", default_timeout=60).run()
    assert not app.exception
    for codigo in ("IPC_VAR_ANUAL", INFLACION):
        app.selectbox(key="indicador").select(codigo).run()
        assert not app.exception
        assert any("Coincide" in s.value for s in app.success)
