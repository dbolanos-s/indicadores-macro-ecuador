from datetime import UTC, datetime

import pytest

from macro_ec.almacen import Almacen
from macro_ec.errores import ErrorIntegridad, ErrorPermanente, FuenteNoDisponible
from macro_ec.http import Cliente


@pytest.mark.parametrize("estado", [429, 500, 503])
def test_error_temporal_se_puede_reintentar(servidor, estado):
    servidor.rutas["/x"] = (estado, b"", {})
    with pytest.raises(FuenteNoDisponible):
        Cliente(pausa=0).obtener(servidor.url + "/x")


def test_404_no_se_reintenta(servidor):
    with pytest.raises(ErrorPermanente):
        Cliente(pausa=0).obtener(servidor.url + "/no-existe")


def test_fuente_apagada(servidor):
    servidor.cerrar()
    with pytest.raises(FuenteNoDisponible):
        Cliente(pausa=0, espera=2).obtener(servidor.url)


def test_se_identifica_y_usa_descarga_condicional(servidor):
    servidor.rutas["/x"] = (200, b"hola", {"ETag": '"1"'})
    cliente = Cliente(pausa=0)
    primera = cliente.obtener(servidor.url + "/x", comprimir=False)
    segunda = cliente.obtener(servidor.url + "/x", etag=primera.etag, comprimir=False)
    assert (primera.estado, segunda.estado, segunda.cuerpo) == (200, 304, b"")
    assert "indicadores-macro-ecuador" in servidor.peticiones[0][1]["User-Agent"]


def test_el_almacen_no_repite_y_detecta_cambios(tmp_path):
    almacen = Almacen(tmp_path)
    ruta, sha = almacen.guardar("f", "r", b"original", datetime(2026, 1, 1, tzinfo=UTC), "json")
    otra, _ = almacen.guardar("f", "r", b"original", datetime(2026, 2, 1, tzinfo=UTC), "json")
    assert ruta == otra
    assert almacen.leer(ruta, sha) == b"original"
    (tmp_path / ruta).write_bytes(b"alterado")
    with pytest.raises(ErrorIntegridad, match="huella"):
        almacen.leer(ruta, sha)
    with pytest.raises(ErrorIntegridad, match="fuera"):
        almacen.leer("../../secreto", sha)
