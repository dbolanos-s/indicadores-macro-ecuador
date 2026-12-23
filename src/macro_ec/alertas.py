"""Alertas: siempre quedan en la base y, si hay un webhook configurado, también se envían."""

import logging

import requests

from .bd import conectar
from .config import Config

log = logging.getLogger("macro_ec")


def alertar(config: Config, nivel: str, tipo: str, mensaje: str, ejecucion: str | None = None):
    """No lanza errores: un fallo al avisar no debe ocultar el problema original."""
    enviada = False
    if config.alerta_webhook:
        try:
            # «text» lo entienden Slack y Teams; «content», Discord. n8n recibe el JSON completo.
            texto = f"[{nivel}] {tipo}: {mensaje}"[:1900]
            r = requests.post(
                config.alerta_webhook,
                json={"text": texto, "content": texto, "nivel": nivel, "tipo": tipo,
                      "ejecucion": ejecucion},
                timeout=10,
            )  # fmt: skip
            r.raise_for_status()
            enviada = True
        except requests.RequestException as e:
            # No se registra la URL: suele contener un secreto.
            log.error("No se pudo enviar la alerta: %s", type(e).__name__)
    try:
        with conectar(config.database_url) as cn:
            cn.execute(
                "INSERT INTO operacion.alerta (ejecucion, nivel, tipo, mensaje, enviada)"
                " VALUES (%s, %s, %s, %s, %s)",
                (ejecucion, nivel, tipo, mensaje[:4000], enviada),
            )
    except Exception:
        log.exception("No se pudo guardar la alerta")
    log.log(logging.ERROR if nivel == "error" else logging.WARNING, "%s: %s", tipo, mensaje)
