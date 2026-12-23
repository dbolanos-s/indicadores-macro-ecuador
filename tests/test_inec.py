import io
import zipfile
from datetime import UTC, datetime

import pytest

from macro_ec.errores import ErrorFormato
from macro_ec.fuentes import inec

PUBLICADA = datetime(2026, 12, 13, tzinfo=UTC)
PAGINA = "https://ejemplo.test/ipc/"


def modificar(contenido: bytes, cambio) -> bytes:
    """Aplica `cambio(nombre, texto)` a cada CSV del ZIP interno."""
    with zipfile.ZipFile(io.BytesIO(contenido)) as externo:
        nombre_interno = externo.namelist()[0]
        interno = zipfile.ZipFile(io.BytesIO(externo.read(nombre_interno)))
    nuevo_interno, nuevo_externo = io.BytesIO(), io.BytesIO()
    with zipfile.ZipFile(nuevo_interno, "w") as z:
        for i in interno.infolist():
            datos = interno.read(i)
            if i.filename.endswith(".csv"):
                datos = cambio(i.filename, datos.decode("utf-8")).encode("utf-8")
            z.writestr(i, datos)
    with zipfile.ZipFile(nuevo_externo, "w") as z:
        z.writestr(nombre_interno, nuevo_interno.getvalue())
    return nuevo_externo.getvalue()


def test_lee_las_tres_series_reales(datos):
    candidatos = inec.leer_series(datos("inec_ipc_2026_11.zip"), PUBLICADA)
    por_indicador = {}
    for c in candidatos:
        por_indicador.setdefault(c.indicador, {})[c.periodo_texto] = c.valor_texto
    # Meses de enero de 1969 a noviembre de 2026, y desde febrero de 1969 y enero de 1970.
    assert {k: len(v) for k, v in por_indicador.items()} == {
        "IPC_NACIONAL_JUL25_JUN26": 695,
        "IPC_VAR_MENSUAL": 694,
        "IPC_VAR_ANUAL": 683,
    }
    assert por_indicador["IPC_VAR_ANUAL"]["2026-11"] == "2.00134503089527"
    assert "2026-12" not in por_indicador["IPC_VAR_ANUAL"]
    assert all(c.problema is None for c in candidatos)


@pytest.mark.parametrize(
    ("viejo", "nuevo", "mensaje"),
    [
        ('"Enero","Febrero"', '"Febrero","Enero"', "columnas"),
        ("BASE JULIO 2025 - JUNIO 2026 = 100", "BASE 2030 = 100", "base"),
        ("(Porcentaje)", "(Proporción)", "unidad"),
        ("SERIE HISTÓRICA", "EVOLUCIÓN", "Faltan cuadros"),
    ],
)
def test_un_cambio_de_formato_detiene_la_carga(datos, viejo, nuevo, mensaje):
    contenido = modificar(datos("inec_ipc_2026_11.zip"), lambda _, t: t.replace(viejo, nuevo))
    with pytest.raises(ErrorFormato, match=mensaje):
        inec.leer_series(contenido, PUBLICADA)


def test_un_anio_que_desaparece_detiene_la_carga(datos):
    def sin_2000(_, texto):
        return "\n".join(x for x in texto.splitlines() if not x.startswith('"2000"'))

    with pytest.raises(ErrorFormato, match="anuncia"):
        inec.leer_series(modificar(datos("inec_ipc_2026_11.zip"), sin_2000), PUBLICADA)


def test_archivo_que_no_es_zip():
    with pytest.raises(ErrorFormato, match="ZIP"):
        inec.leer_series(b"<html>error</html>", PUBLICADA)


def test_enlace_del_mes():
    pagina = b'<a href="/docs/2026/noviembre/Tabulados_y_series_historicas_CSV.zip">CSV</a>'
    assert inec.buscar_enlace(pagina, PAGINA) == (
        "https://ejemplo.test/docs/2026/noviembre/Tabulados_y_series_historicas_CSV.zip"
    )


@pytest.mark.parametrize(
    "pagina",
    [
        b"<html>sin enlaces</html>",
        b'<a href="https://otro.test/x/Tabulados_y_series_historicas_CSV.zip">',
    ],
)
def test_enlace_ausente_o_de_otro_sitio(pagina):
    with pytest.raises(ErrorFormato):
        inec.buscar_enlace(pagina, PAGINA)
