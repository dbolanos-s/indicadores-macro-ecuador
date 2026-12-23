"""Carga de indicadores de Ecuador desde el Banco Mundial y el INEC."""

import os

import pendulum
from airflow.sdk import dag, get_current_context, task, task_group
from comun import ARGUMENTOS, sin_reintento_si_es_permanente

from macro_ec.alertas import alertar
from macro_ec.catalogo import BANCO_MUNDIAL, INEC, indicadores_de
from macro_ec.config import Config
from macro_ec.flujo import Flujo


@dag(
    dag_id="indicadores_macro",
    description="Extrae, valida y carga indicadores del Banco Mundial y del INEC",
    # Sin PROGRAMACION, el DAG solo corre cuando alguien lo lanza.
    schedule=os.environ.get("PROGRAMACION") or None,
    start_date=pendulum.datetime(2026, 12, 1, tz="America/Guayaquil"),
    catchup=False,
    max_active_runs=1,
    default_args=ARGUMENTOS,
    tags=["etl", "ecuador"],
    doc_md=__doc__,
)
def indicadores_macro():
    @task
    def abrir() -> int:
        run_id = get_current_context()["run_id"]
        proceso = "programado" if run_id.startswith("scheduled__") else "manual"
        return Flujo().abrir(f"indicadores_macro__{run_id}", proceso)

    # Una petición a la vez para no sobrecargar la fuente.
    @task(max_active_tis_per_dag=1)
    @sin_reintento_si_es_permanente
    def extraer_indicador(ejecucion: int, indicador: str) -> int:
        return Flujo().extraer_banco_mundial(ejecucion, indicador)

    @task
    @sin_reintento_si_es_permanente
    def extraer_archivo(ejecucion: int) -> int:
        return Flujo().extraer_inec(ejecucion)

    @task
    @sin_reintento_si_es_permanente
    def validar(consulta: int) -> int:
        Flujo().validar(consulta)
        return consulta

    @task
    def cargar(consulta: int) -> dict:
        return Flujo().cargar(consulta)

    @task_group
    def banco_mundial(ejecucion):
        consultas = extraer_indicador.partial(ejecucion=ejecucion).expand(
            indicador=indicadores_de(BANCO_MUNDIAL)
        )
        return cargar.expand(consulta=validar.expand(consulta=consultas))

    @task_group
    def inec(ejecucion):
        return cargar(validar(extraer_archivo(ejecucion)))

    # all_done: si una fuente falla, lo que sí se cargó también se comprueba.
    @task(trigger_rule="all_done")
    @sin_reintento_si_es_permanente
    def comprobar(ejecucion: int) -> None:
        ti = get_current_context()["ti"]
        cargas = _cargas(ti)
        r = Flujo().comprobar(ejecucion, [c for grupo in cargas.values() for c in grupo])
        for mensaje in r["mensajes"]:
            alertar(Config(), "aviso", "calidad", mensaje, ti.run_id)

    @task(trigger_rule="all_done", retries=0)
    def cerrar(ejecucion: int) -> None:
        cargas = _cargas(get_current_context()["ti"])
        esperadas = {BANCO_MUNDIAL: len(indicadores_de(BANCO_MUNDIAL)), INEC: 1}
        correctas = [f for f, n in esperadas.items() if len(cargas[f]) == n]
        r = Flujo().cerrar(ejecucion, correctas, list(esperadas))
        if r["estado"] != "correcta":
            # Sin esto, Airflow mostraría en verde una ejecución incompleta.
            raise RuntimeError(f"Ejecución {r['estado']}. Sin cargar: {', '.join(r['fallidas'])}")

    ejecucion = abrir()
    fuentes = [banco_mundial(ejecucion), inec(ejecucion)]
    comprobacion = comprobar(ejecucion)
    fuentes >> comprobacion >> cerrar(ejecucion)


def _cargas(ti) -> dict[str, list[dict]]:
    """Resultados de las tareas de carga que terminaron bien."""
    salida = {}
    for fuente in (BANCO_MUNDIAL, INEC):
        valor = ti.xcom_pull(task_ids=f"{fuente}.cargar")
        valores = [valor] if isinstance(valor, dict) else list(valor or [])
        salida[fuente] = [v for v in valores if v]
    return salida


indicadores_macro()
