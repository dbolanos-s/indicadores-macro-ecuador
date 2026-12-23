"""Línea de comandos: `macro-ec --help`."""

import argparse
import json
import logging
import sys
from datetime import UTC, datetime

from psycopg.rows import dict_row

from . import bd, trazabilidad
from .config import Config
from .flujo import Flujo


def _imprimir(datos) -> None:
    print(json.dumps(datos, indent=2, ensure_ascii=False, default=str))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="macro-ec", description=__doc__)
    sub = p.add_subparsers(dest="orden", required=True)
    sub.add_parser("migrar", help="crea o actualiza las tablas")
    sub.add_parser("ejecutar", help="extrae, valida y carga sin Airflow")
    sub.add_parser("historial", help="carga las versiones antiguas del Banco Mundial")
    sub.add_parser("verificar", help="compara cada cifra con su original")
    t = sub.add_parser("trazar", help="muestra de dónde salió una cifra")
    t.add_argument("indicador")
    t.add_argument("periodo", help="AAAA o AAAA-MM")
    a = p.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    config = Config()

    if a.orden == "migrar":
        with bd.conectar(config.database_url) as cn:
            _imprimir({"aplicadas": bd.migrar(cn)})
        return 0
    if a.orden in ("ejecutar", "historial"):
        clave = f"cli__{datetime.now(UTC).isoformat()}"
        r = Flujo(config).ejecutar(clave, historial=a.orden == "historial")
        _imprimir(r)
        return 0 if r["estado"] == "correcta" else 1
    almacen = Flujo(config).almacen
    if a.orden == "verificar":
        r = trazabilidad.verificar_todo(config.database_url, almacen)
        _imprimir(r)
        return 1 if r["fallos"] else 0

    fecha = f"{a.periodo}-01-01" if len(a.periodo) == 4 else f"{a.periodo}-01"
    with bd.conectar(config.database_url) as cn, cn.cursor(row_factory=dict_row) as cur:
        cifra = cur.execute(
            "SELECT * FROM analitica.trazabilidad WHERE indicador = %s AND periodo = %s::date",
            (a.indicador, fecha),
        ).fetchone()
        versiones = cur.execute(
            "SELECT version, valor, publicada_en::date AS publicada, cambio_relativo_pct"
            " FROM analitica.versiones WHERE indicador = %s AND periodo = %s::date"
            " ORDER BY version",
            (a.indicador, fecha),
        ).fetchall()
    if not cifra:
        print(f"No hay un valor de {a.indicador} para {a.periodo}", file=sys.stderr)
        return 1
    original = trazabilidad.Original(almacen.leer(cifra["ruta"], cifra["sha256"]))
    problema = trazabilidad.comprobar_cifra(original, cifra)
    _imprimir(
        {
            **{k: cifra[k] for k in ("valor", "url", "consultada_en", "ruta", "sha256")},
            "posicion": trazabilidad.describir(cifra["ubicacion"]),
            "comprobacion": problema or "el original contiene el mismo valor",
            "versiones": versiones,
        }
    )
    return 1 if problema else 0


if __name__ == "__main__":
    sys.exit(main())
