"""Pasos del pipeline. Los usan por igual el DAG de Airflow y la línea de comandos.

Entre pasos solo viajan identificadores: los datos quedan en la base y en el almacén.
Repetir un paso con los mismos identificadores deja el mismo resultado.
"""

import json
import logging
from importlib import resources
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import trazabilidad
from .almacen import Almacen
from .bd import BLOQUEO, conectar
from .catalogo import BANCO_MUNDIAL, INDICADORES, INEC, indicadores_de
from .config import Config
from .errores import ErrorFormato, ErrorIntegridad
from .fuentes import banco_mundial, inec
from .http import Cliente, Respuesta
from .validacion import validar

log = logging.getLogger("macro_ec")
CAMBIO_NOTABLE_PCT = 0.1  # revisiones menores se registran, pero no generan aviso


class Flujo:
    def __init__(self, config: Config | None = None):
        self.config = config or Config()
        self.almacen = Almacen(self.config.ruta_crudo)
        self.cliente = Cliente(self.config.pausa_segundos, self.config.espera_segundos)

    def _cn(self) -> psycopg.Connection:
        return conectar(self.config.database_url)

    # --- Ejecución -------------------------------------------------------------------------

    def abrir(self, clave: str, proceso: str) -> int:
        with self._cn() as cn:
            return cn.execute(
                "INSERT INTO operacion.ejecucion (clave, proceso) VALUES (%s, %s)"
                " ON CONFLICT (clave) DO UPDATE SET estado = 'en_curso', terminada = NULL"
                " RETURNING id",
                (clave, proceso),
            ).fetchone()[0]

    def cerrar(self, ejecucion_id: int, fuentes_correctas: list[str], esperadas: list[str]) -> dict:
        """Guarda el resultado. «parcial» significa que alguna fuente no se cargó."""
        fallidas = sorted(set(esperadas) - set(fuentes_correctas))
        estado = "correcta" if not fallidas else "parcial" if fuentes_correctas else "fallida"
        with self._cn() as cn:
            fila = cn.execute(
                "UPDATE operacion.ejecucion SET terminada = clock_timestamp(), estado = %s,"
                " resumen = resumen || %s WHERE id = %s RETURNING resumen",
                (estado, Jsonb({"fuentes_fallidas": fallidas}), ejecucion_id),
            ).fetchone()
        return {"estado": estado, "fallidas": fallidas, "resumen": fila[0]}

    # --- Extracción ------------------------------------------------------------------------

    def extraer_banco_mundial(self, ejecucion_id: int, indicador: str) -> int:
        r = self.cliente.obtener(banco_mundial.url_vigente(self.config.bm_api, indicador))
        return self._registrar(ejecucion_id, BANCO_MUNDIAL, indicador, "vigente", r, "json")

    def extraer_historial_banco_mundial(self, ejecucion_id: int, indicador: str) -> int:
        lista = self.cliente.obtener(banco_mundial.url_versiones(self.config.bm_api))
        versiones = banco_mundial.leer_versiones(lista.cuerpo, self.config.bm_historial_desde)
        if not versiones:
            raise ErrorFormato("El Banco Mundial no devolvió versiones para el rango pedido")
        r = self.cliente.obtener(
            banco_mundial.url_historial(self.config.bm_api, indicador, versiones)
        )
        return self._registrar(ejecucion_id, BANCO_MUNDIAL, indicador, "historial", r, "json")

    def extraer_inec(self, ejecucion_id: int) -> int:
        pagina = self.cliente.obtener(self.config.inec_pagina)
        enlace = inec.buscar_enlace(pagina.cuerpo, pagina.url)
        anterior = self._consulta_reutilizable(INEC, inec.RECURSO, enlace)
        if anterior:
            r = self.cliente.obtener(enlace, anterior["etag"], anterior["modificada"])
        else:
            r = self.cliente.obtener(enlace)
        return self._registrar(ejecucion_id, INEC, inec.RECURSO, "vigente", r, "zip", anterior)

    def _consulta_reutilizable(self, fuente: str, recurso: str, url: str) -> dict | None:
        """Última consulta del mismo archivo, siempre que el original siga intacto."""
        with self._cn() as cn, cn.cursor(row_factory=dict_row) as cur:
            fila = cur.execute(
                "SELECT ruta, sha256, bytes, etag, modificada FROM operacion.consulta"
                " WHERE fuente = %s AND recurso = %s AND url = %s"
                " AND modalidad = 'vigente' AND (etag IS NOT NULL OR modificada IS NOT NULL)"
                " ORDER BY consultada_en DESC LIMIT 1",
                (fuente, recurso, url),
            ).fetchone()
        if not fila:
            return None
        try:
            self.almacen.leer(fila["ruta"], fila["sha256"])
        except ErrorIntegridad as e:
            log.warning("Se descargará de nuevo: %s", e)
            return None
        return fila

    def _registrar(
        self,
        ejecucion_id: int,
        fuente: str,
        recurso: str,
        modalidad: str,
        r: Respuesta,
        extension: str,
        anterior: dict | None = None,
    ) -> int:
        """Guarda el original antes de interpretarlo: si el formato cambió, queda la evidencia."""
        if r.estado == 304:
            ruta, sha, tamano = anterior["ruta"], anterior["sha256"], anterior["bytes"]
            etag, modificada = r.etag or anterior["etag"], r.modificada or anterior["modificada"]
        else:
            ruta, sha = self.almacen.guardar(fuente, recurso, r.cuerpo, r.consultada_en, extension)
            tamano, etag, modificada = len(r.cuerpo), r.etag, r.modificada
        with self._cn() as cn:
            consulta_id = cn.execute(
                "INSERT INTO operacion.consulta (ejecucion_id, fuente, recurso, modalidad, url,"
                " consultada_en, estado_http, etag, modificada, ruta, sha256, bytes)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (ejecucion_id, fuente, recurso, modalidad, r.url, r.consultada_en, r.estado,
                 etag, modificada, ruta, sha, tamano),
            ).fetchone()[0]  # fmt: skip
        log.info("Consulta %s: %s HTTP %s, %s bytes", consulta_id, recurso, r.estado, tamano)
        return consulta_id

    # --- Validación ------------------------------------------------------------------------

    def validar(self, consulta_id: int) -> dict[str, int]:
        with self._cn() as cn, cn.cursor(row_factory=dict_row) as cur:
            q = cur.execute(
                "SELECT * FROM operacion.consulta WHERE id = %s", (consulta_id,)
            ).fetchone()
        contenido = self.almacen.leer(q["ruta"], q["sha256"])
        if q["fuente"] == INEC:
            publicada = inec.fecha_publicacion(q["modificada"])
            candidatos = inec.leer_series(contenido, publicada)
        elif q["modalidad"] == "historial":
            candidatos = banco_mundial.leer_historial(contenido, q["recurso"])
        else:
            candidatos = banco_mundial.leer_vigente(contenido, q["recurso"])
        v = validar(candidatos)
        if not v.registros:
            raise ErrorFormato(f"Ninguno de los {len(candidatos)} valores superó la validación")

        with self._cn() as cn, cn.cursor() as cur:
            # Se reemplaza lo preparado: repetir la tarea no acumula filas.
            cur.execute("DELETE FROM preparacion.registro WHERE consulta_id = %s", (consulta_id,))
            with cur.copy(
                "COPY preparacion.registro (consulta_id, indicador, periodo, publicada_en, valor,"
                " valor_texto, ubicacion) FROM STDIN"
            ) as copia:
                for r in v.registros:
                    copia.write_row(
                        (consulta_id, r.indicador, r.periodo, r.publicada_en, r.valor,
                         r.valor_texto, Jsonb(r.ubicacion))
                    )  # fmt: skip
            cur.executemany(
                """
                INSERT INTO operacion.rechazo AS x (fuente, indicador, periodo_texto, periodo,
                    valor_texto, motivo, detalle, ubicacion, primera_consulta, ultima_consulta)
                SELECT %(fuente)s, %(indicador)s, %(texto)s, %(periodo)s, %(valor)s,
                       CASE WHEN r THEN 'valor_retirado' ELSE %(motivo)s END,
                       CASE WHEN r THEN 'La fuente dejó en blanco un valor que antes publicaba.'
                                        ' Se conserva el último conocido' ELSE %(detalle)s END,
                       %(ubicacion)s, %(consulta)s, %(consulta)s
                FROM (SELECT %(motivo)s = 'valor_vacio' AND EXISTS (
                        SELECT FROM nucleo.observacion WHERE indicador = %(indicador)s
                        AND periodo = %(periodo)s::date AND fuente = %(fuente)s) AS r) AS t
                ON CONFLICT (fuente, indicador, periodo_texto, valor_texto, motivo)
                DO UPDATE SET ultima_consulta = excluded.ultima_consulta,
                              detalle = excluded.detalle, ubicacion = excluded.ubicacion
                WHERE excluded.ultima_consulta >= x.ultima_consulta
                """,
                [
                    {
                        "fuente": q["fuente"], "indicador": r.indicador, "texto": r.periodo_texto,
                        "periodo": r.periodo, "valor": r.valor_texto, "motivo": r.motivo,
                        "detalle": r.detalle, "ubicacion": Jsonb(r.ubicacion),
                        "consulta": consulta_id,
                    }
                    for r in v.rechazos
                ],
            )  # fmt: skip
            conteo = {
                "leidos": len(candidatos),
                "aceptados": len(v.registros),
                "rechazados": len(v.rechazos),
            }
            cur.execute(
                "UPDATE operacion.consulta SET leidos = %(leidos)s, aceptados = %(aceptados)s,"
                " rechazados = %(rechazados)s WHERE id = %(id)s",
                {**conteo, "id": consulta_id},
            )
        log.info("Consulta %s validada: %s", consulta_id, conteo)
        return conteo

    # --- Carga -----------------------------------------------------------------------------

    def cargar(self, consulta_id: int) -> dict[str, int]:
        sql = (resources.files("macro_ec") / "sql" / "cargar.sql").read_text(encoding="utf-8")
        with self._cn() as cn:
            cn.execute("SELECT pg_advisory_xact_lock(%s)", (BLOQUEO,))
            # ClientCursor permite enviar el archivo completo con su parámetro.
            psycopg.ClientCursor(cn).execute(sql, {"consulta": consulta_id})
            nuevas, revisadas, sin_cambio = cn.execute(
                "SELECT nuevas, revisadas, sin_cambio FROM conteo"
            ).fetchone()
            versiones = cn.execute(
                "SELECT count(*) FROM nucleo.version_observacion WHERE consulta_id = %s",
                (consulta_id,),
            ).fetchone()[0]
            cn.execute("DELETE FROM preparacion.registro WHERE consulta_id = %s", (consulta_id,))
        conteo = {
            "nuevas": nuevas,
            "revisadas": revisadas,
            "sin_cambio": sin_cambio,
            "versiones": versiones,
        }
        log.info("Consulta %s cargada: %s", consulta_id, conteo)
        return conteo

    # --- Comprobación ----------------------------------------------------------------------

    def comprobar(self, ejecucion_id: int, cargas: list[dict[str, int]]) -> dict[str, Any]:
        """Contrasta cada cifra vigente con su original y reúne los avisos de la ejecución."""
        resultado = trazabilidad.verificar_todo(self.config.database_url, self.almacen)
        with self._cn() as cn:
            faltan = [
                i
                for i in INDICADORES
                if not cn.execute(
                    "SELECT 1 FROM nucleo.observacion WHERE indicador = %s LIMIT 1", (i,)
                ).fetchone()
            ]
            avisos = [
                f"{n} rechazos nuevos por {m} en {i}"
                for i, m, n in cn.execute(
                    "SELECT r.indicador, r.motivo, count(*) FROM operacion.rechazo r"
                    " JOIN operacion.consulta c ON c.id = r.primera_consulta"
                    " WHERE c.ejecucion_id = %s AND r.motivo <> 'valor_vacio'"
                    " GROUP BY 1, 2 ORDER BY 1, 2",
                    (ejecucion_id,),
                )
            ]
            avisos += [
                f"{i} {p}: la fuente cambió {a} por {v} ({float(c):+.2f} %)"
                for i, p, a, v, c in cn.execute(
                    "SELECT r.indicador, r.periodo_texto, r.valor_anterior, r.valor,"
                    " r.cambio_relativo_pct FROM analitica.revisiones r"
                    " JOIN operacion.consulta q ON q.sha256 = r.sha256 AND q.ruta = r.ruta"
                    " WHERE q.ejecucion_id = %s AND r.modalidad = 'vigente'"
                    " AND r.consultada_en = q.consultada_en"
                    " AND abs(r.cambio_relativo_pct) >= %s ORDER BY 1, 2",
                    (ejecucion_id, CAMBIO_NOTABLE_PCT),
                )
            ]
            totales = {
                k: sum(c.get(k, 0) for c in cargas)
                for k in ("nuevas", "revisadas", "sin_cambio", "versiones")
            }
            resumen = {
                **totales,
                "cifras_comprobadas": resultado["comprobadas"],
                "cifras_sin_respaldo": len(resultado["fallos"]),
                "avisos": len(avisos),
            }
            cn.execute(
                "UPDATE operacion.ejecucion SET resumen = %s WHERE id = %s",
                (Jsonb(resumen), ejecucion_id),
            )
        if resultado["fallos"]:
            raise ErrorIntegridad(
                f"{len(resultado['fallos'])} cifras no coinciden con su original: "
                + json.dumps(resultado["fallos"][:3], ensure_ascii=False)
            )
        if faltan:
            avisos.append(f"Indicadores sin datos: {', '.join(faltan)}")
        log.info("Comprobación: %s", resumen)
        return {**resumen, "mensajes": avisos}

    # --- Todo junto, sin Airflow -----------------------------------------------------------

    def ejecutar(self, clave: str, historial: bool = False) -> dict[str, Any]:
        """Hace lo mismo que el DAG, en serie y sin reintentos. Útil para desarrollar."""
        ejecucion = self.abrir(clave, "historial" if historial else "manual")
        if historial:
            ramas = {BANCO_MUNDIAL: [
                (self.extraer_historial_banco_mundial, i) for i in indicadores_de(BANCO_MUNDIAL)
            ]}  # fmt: skip
        else:
            ramas = {
                BANCO_MUNDIAL: [
                    (self.extraer_banco_mundial, i) for i in indicadores_de(BANCO_MUNDIAL)
                ],
                INEC: [(self.extraer_inec,)],
            }
        cargas, correctas, errores = [], [], {}
        for fuente, pasos in ramas.items():
            try:
                for paso, *args in pasos:
                    consulta = paso(ejecucion, *args)
                    self.validar(consulta)
                    cargas.append(self.cargar(consulta))
                correctas.append(fuente)
            except Exception as e:  # una fuente caída no detiene a la otra
                log.exception("Falló %s", fuente)
                errores[fuente] = f"{type(e).__name__}: {e}"
        comprobacion = self.comprobar(ejecucion, cargas)
        cierre = self.cerrar(ejecucion, correctas, list(ramas))
        return {"estado": cierre["estado"], "errores": errores, **comprobacion}
