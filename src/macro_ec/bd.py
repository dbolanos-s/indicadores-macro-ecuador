"""Conexión, migraciones y catálogo."""

from importlib import resources

import psycopg

from .catalogo import FUENTES, INDICADORES

# Bloqueo para que dos cargas simultáneas no se pisen.
BLOQUEO = 7_204_101


def conectar(url: str) -> psycopg.Connection:
    if not url:
        raise RuntimeError("Falta DATABASE_URL")
    return psycopg.connect(url, connect_timeout=10, application_name="macro-ec")


def migrar(cn: psycopg.Connection) -> list[str]:
    """Aplica las migraciones pendientes y sincroniza el catálogo."""
    aplicadas = []
    with cn.transaction():
        cn.execute("SELECT pg_advisory_xact_lock(%s)", (BLOQUEO,))
        cn.execute(
            "CREATE TABLE IF NOT EXISTS public.migracion"
            " (nombre text PRIMARY KEY, aplicada_en timestamptz NOT NULL DEFAULT now())"
        )
        hechas = {n for (n,) in cn.execute("SELECT nombre FROM public.migracion")}
        carpeta = resources.files("macro_ec") / "sql" / "migraciones"
        for archivo in sorted(carpeta.iterdir(), key=lambda a: a.name):
            if archivo.name.endswith(".sql") and archivo.name not in hechas:
                cn.execute(archivo.read_text(encoding="utf-8"))
                cn.execute("INSERT INTO public.migracion (nombre) VALUES (%s)", (archivo.name,))
                aplicadas.append(archivo.name)
        with cn.cursor() as cur:
            cur.executemany(
                "INSERT INTO nucleo.fuente (codigo, nombre, url, licencia, atribucion)"
                " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (codigo) DO UPDATE SET"
                " (nombre, url, licencia, atribucion) ="
                " (excluded.nombre, excluded.url, excluded.licencia, excluded.atribucion)",
                [(f.codigo, f.nombre, f.url, f.licencia, f.atribucion) for f in FUENTES.values()],
            )
            cur.executemany(
                "INSERT INTO nucleo.indicador (codigo, fuente, nombre, unidad, frecuencia,"
                " minimo, maximo, descripcion) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
                " ON CONFLICT (codigo) DO UPDATE SET"
                " (nombre, unidad, minimo, maximo, descripcion) = (excluded.nombre,"
                " excluded.unidad, excluded.minimo, excluded.maximo, excluded.descripcion)",
                [
                    (i.codigo, i.fuente, i.nombre, i.unidad, i.frecuencia, i.minimo, i.maximo,
                     i.descripcion)
                    for i in INDICADORES.values()
                ],
            )  # fmt: skip
    return aplicadas
