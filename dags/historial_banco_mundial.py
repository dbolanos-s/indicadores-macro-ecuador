"""Carga las versiones antiguas que publicó el Banco Mundial.

Se lanza a mano: una vez al instalar y, si se quiere, cuando el Banco publique versiones nuevas.
"""

import pendulum
from airflow.sdk import dag, get_current_context, task
from comun import ARGUMENTOS, sin_reintento_si_es_permanente

from macro_ec.catalogo import BANCO_MUNDIAL, indicadores_de
from macro_ec.flujo import Flujo


@dag(
    dag_id="historial_banco_mundial",
    description="Recupera las revisiones publicadas por el Banco Mundial",
    schedule=None,
    start_date=pendulum.datetime(2026, 12, 1, tz="America/Guayaquil"),
    catchup=False,
    max_active_runs=1,
    default_args=ARGUMENTOS,
    tags=["etl", "ecuador", "manual"],
    doc_md=__doc__,
)
def historial_banco_mundial():
    @task
    def abrir() -> int:
        clave = f"historial_banco_mundial__{get_current_context()['run_id']}"
        return Flujo().abrir(clave, "historial")

    @task(max_active_tis_per_dag=1)
    @sin_reintento_si_es_permanente
    def extraer(ejecucion: int, indicador: str) -> int:
        return Flujo().extraer_historial_banco_mundial(ejecucion, indicador)

    @task
    @sin_reintento_si_es_permanente
    def validar(consulta: int) -> int:
        Flujo().validar(consulta)
        return consulta

    @task
    def cargar(consulta: int) -> dict:
        return Flujo().cargar(consulta)

    @task(trigger_rule="all_done", retries=0)
    def cerrar(ejecucion: int) -> None:
        cargas = [c for c in get_current_context()["ti"].xcom_pull(task_ids="cargar") or [] if c]
        completa = len(cargas) == len(indicadores_de(BANCO_MUNDIAL))
        flujo = Flujo()
        flujo.comprobar(ejecucion, cargas)
        flujo.cerrar(ejecucion, [BANCO_MUNDIAL] if completa else [], [BANCO_MUNDIAL])
        if not completa:
            raise RuntimeError("No se cargaron todas las series del historial")

    ejecucion = abrir()
    consultas = extraer.partial(ejecucion=ejecucion).expand(indicador=indicadores_de(BANCO_MUNDIAL))
    cargar.expand(consulta=validar.expand(consulta=consultas)) >> cerrar(ejecucion)


historial_banco_mundial()
