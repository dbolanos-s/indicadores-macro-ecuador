"""Se ejecutan dentro del contenedor de Airflow (Airflow no funciona en Windows)."""

import sys
from pathlib import Path

import pytest

pytest.importorskip("airflow", reason="Airflow no está instalado: use el contenedor")
pytestmark = pytest.mark.airflow
DAGS = Path(__file__).parent.parent / "dags"
sys.path.insert(0, str(DAGS))


@pytest.fixture(scope="module")
def dags():
    import historial_banco_mundial
    import indicadores_macro

    return {
        "semanal": indicadores_macro.indicadores_macro(),
        "historial": historial_banco_mundial.historial_banco_mundial(),
    }


def test_solo_el_semanal_esta_programado(dags):
    assert dags["semanal"].schedule == "0 7 * * 1"
    assert dags["historial"].schedule is None
    assert not dags["semanal"].catchup


def test_reintentos_y_alertas(dags):
    for dag in dags.values():
        for tarea in dag.tasks:
            assert tarea.on_failure_callback, f"{tarea.task_id} no avisa si falla"
            assert tarea.retries == (0 if tarea.task_id == "cerrar" else 3)


def test_las_fuentes_son_independientes(dags):
    dag = dags["semanal"]
    assert (
        dag.get_task("inec.cargar")
        .get_flat_relative_ids(upstream=True)
        .isdisjoint(t for t in dag.task_ids if t.startswith("banco_mundial."))
    )
    for t in ("comprobar", "cerrar"):
        assert dag.get_task(t).trigger_rule == "all_done"


def test_un_cambio_de_formato_no_se_reintenta():
    from airflow.sdk.exceptions import AirflowFailException
    from comun import sin_reintento_si_es_permanente

    from macro_ec.errores import ErrorFormato, FuenteNoDisponible

    def lanzar(error):
        raise error

    with pytest.raises(AirflowFailException, match="ErrorFormato"):
        sin_reintento_si_es_permanente(lanzar)(ErrorFormato("x"))
    with pytest.raises(FuenteNoDisponible):  # esta sí se reintenta
        sin_reintento_si_es_permanente(lanzar)(FuenteNoDisponible("x"))
