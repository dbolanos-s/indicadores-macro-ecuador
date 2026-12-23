"""Piezas que comparten los DAG: reintentos, alertas y traducción de errores."""

import os
from datetime import timedelta
from functools import wraps

from airflow.sdk.exceptions import AirflowFailException

from macro_ec.alertas import alertar
from macro_ec.config import Config
from macro_ec.errores import ErrorPermanente


def avisar_fallo(context) -> None:
    """Airflow la llama cuando una tarea agota sus reintentos."""
    ti = context["ti"]
    alertar(
        Config(),
        "error",
        "fallo_tarea",
        f"{ti.dag_id}.{ti.task_id} falló en el intento {ti.try_number}: {context.get('exception')}",
        ti.run_id,
    )


ARGUMENTOS = {
    "owner": "datos",
    "retries": 3,
    "retry_delay": timedelta(seconds=int(os.environ.get("REINTENTO_SEGUNDOS") or 60)),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=15),
    "execution_timeout": timedelta(minutes=10),
    "on_failure_callback": avisar_fallo,
}


def sin_reintento_si_es_permanente(funcion):
    """Un cambio de formato no se arregla repitiendo la petición: falla de inmediato."""

    @wraps(funcion)
    def envuelta(*args, **kwargs):
        try:
            return funcion(*args, **kwargs)
        except ErrorPermanente as e:
            raise AirflowFailException(f"{type(e).__name__}: {e}") from e

    return envuelta
