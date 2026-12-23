"""Tablero de consulta: valor, origen y revisiones de cada cifra. Solo lee la base."""

import os
from pathlib import Path

import altair as alt
import pandas as pd
import psycopg
import streamlit as st
from psycopg.rows import dict_row

from macro_ec.almacen import Almacen
from macro_ec.errores import ErrorIntegridad
from macro_ec.trazabilidad import Original, comprobar_cifra, describir

AZUL, NARANJA = "#257de0", "#f47230"
MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre"
DIAS = "domingo lunes martes miércoles jueves viernes sábado"
IDIOMA = {
    "number": {"decimal": ",", "thousands": ".", "grouping": [3], "currency": ["", ""]},
    "time": {
        "dateTime": "%d-%m-%Y %H:%M", "date": "%d-%m-%Y", "time": "%H:%M", "periods": ["AM", "PM"],
        "days": DIAS.split(), "shortDays": [d[:3] for d in DIAS.split()],
        "months": MESES.split(), "shortMonths": [m[:3] for m in MESES.split()],
    },
}  # fmt: skip
MOTIVOS = {
    "valor_vacio": "La fuente no publica un valor",
    "valor_retirado": "La fuente retiró el valor",
    "valor_no_numerico": "No es un número",
    "fuera_de_rango": "Fuera del rango plausible",
    "periodo_invalido": "Período ilegible",
    "periodo_futuro": "Período futuro",
    "esquema_invalido": "Fila con otra estructura",
    "indicador_desconocido": "Indicador desconocido",
    "duplicado": "Repetido",
    "duplicado_contradictorio": "Repetido con valores distintos",
}

st.set_page_config(page_title="Indicadores de Ecuador", page_icon="📈", layout="wide")


@st.cache_data(ttl=60, show_spinner=False)
def consultar(sql: str, parametros: tuple = ()) -> pd.DataFrame:
    url = os.environ["LECTOR_DATABASE_URL"]
    with psycopg.connect(url, connect_timeout=10) as cn, cn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, parametros)
        return pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])


@st.cache_resource(max_entries=8, show_spinner=False)
def abrir_original(ruta: str, sha: str) -> Original:
    return Original(Almacen(Path(os.environ.get("RUTA_CRUDO", "datos/crudo"))).leer(ruta, sha))


def numero(valor, decimales: int = 2) -> str:
    """Formato de Ecuador: punto para miles y coma decimal."""
    texto = f"{float(valor):,.{decimales}f}"
    return texto.replace(",", "·").replace(".", ",").replace("·", ".")


def con_unidad(valor, unidad: str) -> str:
    if unidad == "USD":
        return f"{numero(float(valor) / 1e6, 0)} millones de USD"
    return f"{numero(valor)} %" if unidad.startswith("%") else numero(valor)


def escala(datos: pd.DataFrame, unidad: str) -> tuple[pd.DataFrame, str]:
    datos = datos.assign(valor=datos["valor"].astype(float))
    if unidad == "USD":
        return datos.assign(valor=datos["valor"] / 1e6), "Millones de USD"
    return datos, unidad


def fecha(valor) -> str:
    return pd.Timestamp(valor).tz_convert("America/Guayaquil").strftime("%d-%m-%Y %H:%M")


def tabla(datos: pd.DataFrame) -> None:
    """Tabla con números en formato local. Los enteros no llevan decimales."""
    columnas = {
        c: st.column_config.NumberColumn(format="localized")
        for c in datos.select_dtypes("number").columns
    }
    st.dataframe(datos.round(2), hide_index=True, width="stretch", column_config=columnas)


def serie(datos: pd.DataFrame, titulo_y: str, elegido: str) -> alt.Chart:
    cerca = alt.selection_point(
        name="cerca", nearest=True, on="pointerover", fields=["periodo"], empty=False
    )
    base = alt.Chart(datos).encode(
        x=alt.X("periodo:T", title=None, axis=alt.Axis(format="%Y", grid=False)),
        y=alt.Y("valor:Q", title=titulo_y, axis=alt.Axis(gridColor="#e6e6e6", domain=False)),
        tooltip=[
            alt.Tooltip("periodo_texto:N", title="Período"),
            alt.Tooltip("valor:Q", title=titulo_y, format=",.2f"),
        ],
    )
    return (
        alt.layer(
            base.mark_line(color=AZUL, strokeWidth=2),
            base.mark_point(size=300, opacity=0).add_params(cerca),
            base.mark_rule(color="#bbbbbb").encode(
                opacity=alt.condition(cerca, alt.value(1), alt.value(0))
            ),
            base.mark_point(filled=True, color=NARANJA, size=90, opacity=1).transform_filter(
                alt.datum.periodo_texto == elegido
            ),
        )
        .properties(height=320)
        .configure(locale=IDIOMA)
    )


def vista_cifras() -> None:
    catalogo = consultar(
        "SELECT DISTINCT indicador, nombre, unidad, descripcion, fuente, fuente_nombre,"
        " licencia, atribucion FROM analitica.indicadores ORDER BY fuente DESC, nombre DESC"
    )
    fila = catalogo.set_index("indicador")
    izquierda, derecha = st.columns([2, 1])
    codigo = izquierda.selectbox(
        "Indicador", fila.index, key="indicador",
        format_func=lambda c: f"{fila.nombre[c]} · {fila.fuente_nombre[c]}",
    )  # fmt: skip
    ind = fila.loc[codigo]
    datos = consultar(
        "SELECT periodo, periodo_texto, valor FROM analitica.indicadores"
        " WHERE indicador = %s ORDER BY periodo",
        (codigo,),
    )
    elegido = derecha.selectbox(
        "Período", datos.periodo_texto[::-1], key="periodo",
        help="La cifra elegida se marca en naranja y se rastrea más abajo.",
    )  # fmt: skip
    st.caption(f"{ind.descripcion} Unidad: {ind.unidad}.")

    desde, hasta = int(datos.periodo_texto.iloc[0][:4]), int(datos.periodo_texto.iloc[-1][:4])
    rango = st.slider("Años del gráfico", desde, hasta, (max(desde, hasta - 25), hasta))
    datos = datos.assign(periodo=pd.to_datetime(datos.periodo))
    visibles, titulo = escala(datos[datos.periodo.dt.year.between(*rango)], ind.unidad)
    st.altair_chart(serie(visibles, titulo, elegido), width="stretch")
    with st.expander("Ver los datos en una tabla"):
        tabla(
            visibles[["periodo_texto", "valor"]].rename(
                columns={"periodo_texto": "Período", "valor": titulo}
            ),
        )
    mostrar_origen(codigo, elegido, ind)


def mostrar_origen(codigo: str, periodo: str, ind: pd.Series) -> None:
    dia = f"{periodo}-01-01" if len(periodo) == 4 else f"{periodo}-01"
    cifra = consultar(
        "SELECT * FROM analitica.trazabilidad WHERE indicador = %s AND periodo = %s::date",
        (codigo, dia),
    ).iloc[0]
    st.subheader(f"¿De dónde salió la cifra de {periodo}?")
    try:
        original = abrir_original(cifra.ruta, cifra.sha256)
        problema = comprobar_cifra(original, cifra.to_dict())
    except ErrorIntegridad as e:
        original, problema = None, str(e)

    a, b = st.columns(2)
    with a:
        st.metric(ind.nombre, con_unidad(cifra.valor, ind.unidad))
        if problema:
            st.error(f"No se pudo comprobar: {problema}", icon="❌")
        else:
            st.success("Coincide con la respuesta original guardada.", icon="✅")
        st.markdown(
            f"- **Fuente:** {ind.atribucion} ({ind.licencia})\n"
            f"- **Dirección consultada:** <{cifra.url}>\n"
            f"- **Fecha de consulta:** {fecha(cifra.consultada_en)} (hora de Guayaquil)\n"
            f"- **Fecha de actualización según la fuente:** {cifra.publicada_en:%d-%m-%Y}\n"
            f"- **Posición:** {describir(cifra.ubicacion)}"
        )
    with b:
        if original and not problema:
            st.caption(f"Fragmento del original. Valor exacto: {cifra.valor_texto}")
            st.code(original.fragmento(cifra.ubicacion), language=None, wrap_lines=True, height=230)
        st.caption(f"Archivo: {cifra.ruta}  \nSHA-256: {cifra.sha256}")

    versiones = consultar(
        "SELECT version, valor, cambio_relativo_pct, publicada_en FROM analitica.versiones"
        " WHERE indicador = %s AND periodo = %s::date ORDER BY version",
        (codigo, dia),
    )
    if len(versiones) > 1:
        st.info(f"La fuente cambió esta cifra {len(versiones) - 1} veces. Véalo en «Revisiones».")


def vista_revisiones() -> None:
    st.markdown(
        "Una **revisión** es un valor que la fuente publicó y después cambió. "
        "Las versiones del Banco Mundial indican el mes de publicación, no el día."
    )
    catalogo = consultar(
        "SELECT DISTINCT indicador, nombre, unidad FROM analitica.revisiones ORDER BY nombre"
    ).set_index("indicador")
    if catalogo.empty:
        st.info("Todavía no hay revisiones. Ejecute el DAG `historial_banco_mundial`.")
        return
    a, b = st.columns(2)
    codigo = a.selectbox(
        "Indicador", catalogo.index, format_func=lambda c: catalogo.nombre[c], key="rev_indicador"
    )
    umbral = b.number_input(
        "Ocultar cambios menores a (%)", 0.0, 100.0, 0.1, 0.1,
        help="Cambio relativo frente a la versión anterior.",
    )  # fmt: skip
    ind = catalogo.loc[codigo]
    lista = consultar(
        "SELECT periodo_texto, version, valor_anterior, valor, cambio_relativo_pct, publicada_en"
        " FROM analitica.revisiones WHERE indicador = %s AND abs(cambio_relativo_pct) >= %s"
        " ORDER BY abs(cambio_relativo_pct) DESC",
        (codigo, umbral),
    )
    if lista.empty:
        st.info("Ninguna revisión supera ese umbral.")
        return
    periodos = sorted(lista.periodo_texto.unique(), reverse=True)
    periodo = st.selectbox("Período", periodos, key="rev_periodo")
    versiones = consultar(
        "SELECT version, valor, abs(cambio_relativo_pct) AS cambio, publicada_en"
        " FROM analitica.versiones"
        " WHERE indicador = %s AND periodo_texto = %s ORDER BY version",
        (codigo, periodo),
    )
    versiones, titulo = escala(versiones, ind.unidad)
    # La línea llega hasta hoy porque el último valor sigue vigente.
    versiones = versiones[(versiones.version == 1) | (versiones.cambio.astype(float) >= umbral)]
    versiones["publicada"] = pd.to_datetime(versiones.publicada_en).dt.tz_localize(None)
    final = versiones.tail(1).assign(publicada=pd.Timestamp.now())
    base = alt.Chart(pd.concat([versiones, final])).encode(
        x=alt.X(
            "publicada:T", title="Fecha de publicación", axis=alt.Axis(grid=False, format="%b %Y")
        ),
        y=alt.Y(
            "valor:Q", title=titulo, scale=alt.Scale(zero=False, padding=20),
            axis=alt.Axis(gridColor="#e6e6e6", domain=False),
        ),
    )  # fmt: skip
    puntos = alt.Chart(versiones).encode(
        x="publicada:T", y="valor:Q",
        tooltip=[
            alt.Tooltip("version:Q", title="Versión"),
            alt.Tooltip("publicada:T", title="Publicada", format="%m-%Y"),
            alt.Tooltip("valor:Q", title=titulo, format=",.2f"),
        ],
    )  # fmt: skip
    st.markdown(f"**{ind.nombre} de {periodo}: qué valor publicaba la fuente en cada fecha**")
    st.altair_chart(
        alt.layer(
            base.mark_line(color=AZUL, strokeWidth=2, interpolate="step-after"),
            puntos.mark_point(filled=True, color=AZUL, size=90, opacity=1),
        )
        .properties(height=280)
        .configure(locale=IDIOMA),
        width="stretch",
    )
    st.caption("El eje vertical no empieza en cero, para que se vean los cambios.")
    st.markdown(f"**Revisiones de todos los períodos ({len(lista)})**")
    divisor, columna = (
        (1e6, " (millones de USD)") if ind.unidad == "USD" else (1, f" ({ind.unidad})")
    )
    tabla(
        pd.DataFrame(
            {
                "Período": lista.periodo_texto,
                "Publicada": pd.to_datetime(lista.publicada_en).dt.strftime("%m-%Y"),
                f"Antes{columna}": lista.valor_anterior.astype(float) / divisor,
                f"Después{columna}": lista.valor.astype(float) / divisor,
                "Cambio relativo (%)": lista.cambio_relativo_pct.astype(float).round(2),
            }
        ),
    )


def vista_calidad() -> None:
    ejecuciones = consultar(
        "SELECT iniciada, proceso, estado, segundos, resumen FROM analitica.ejecuciones"
        " ORDER BY id DESC LIMIT 20"
    )
    if ejecuciones.empty:
        st.info("Todavía no hay ejecuciones.")
        return
    totales = consultar(
        "SELECT (SELECT count(*) FROM analitica.indicadores) AS cifras,"
        " (SELECT count(*) FROM analitica.revisiones) AS revisiones,"
        " (SELECT count(*) FROM analitica.rechazos) AS rechazos"
    ).iloc[0]
    iconos = {"correcta": "✅ Correcta", "parcial": "⚠️ Parcial", "fallida": "❌ Fallida"}
    a, b, c, d = st.columns(4)
    a.metric("Última ejecución", iconos.get(ejecuciones.estado[0], "⏳ En curso"))
    b.metric("Cifras cargadas", numero(totales.cifras, 0))
    c.metric("Revisiones registradas", numero(totales.revisiones, 0))
    d.metric("Registros rechazados", numero(totales.rechazos, 0))

    st.subheader("Ejecuciones recientes")
    r = pd.json_normalize(ejecuciones.resumen.tolist()).reindex(
        columns=["nuevas", "revisadas", "sin_cambio", "cifras_comprobadas"]
    )
    tabla(
        pd.DataFrame(
            {
                "Inicio": ejecuciones.iniciada.map(fecha),
                "Proceso": ejecuciones.proceso,
                "Estado": ejecuciones.estado.map(lambda e: iconos.get(e, "⏳ En curso")),
                "Segundos": ejecuciones.segundos.astype(float),
                "Nuevas": r.nuevas,
                "Revisadas": r.revisadas,
                "Sin cambio": r.sin_cambio,
                "Comprobadas": r.cifras_comprobadas,
            }
        ),
    )

    st.subheader("Registros rechazados")
    st.caption("No se corrigen ni se completan. Se guardan con su motivo.")
    rechazos = consultar(
        "SELECT nombre, periodo_texto, valor_texto, motivo, detalle, visto_primero, visto_ultimo"
        " FROM analitica.rechazos ORDER BY nombre, periodo_texto"
    )
    tabla(
        pd.DataFrame(
            {
                "Indicador": rechazos.nombre,
                "Período": rechazos.periodo_texto,
                "Valor recibido": rechazos.valor_texto.fillna("(vacío)"),
                "Motivo": rechazos.motivo.map(lambda m: MOTIVOS.get(m, m)),
                "Visto por última vez": rechazos.visto_ultimo.map(fecha),
            }
        ),
    )

    st.subheader("¿Coinciden las dos fuentes?")
    contraste = consultar(
        "SELECT anio, inec_pct, banco_mundial_pct, diferencia_pp FROM analitica.contraste_inflacion"
        " WHERE anio >= 2005 ORDER BY anio DESC"
    )
    st.caption(
        "Inflación anual promedio calculada con el índice del INEC, frente a la que publica el "
        "Banco Mundial. Este cita al FMI como origen de su dato, así que la coincidencia no es una "
        "confirmación independiente."
    )
    tabla(
        pd.DataFrame(
            {
                "Año": contraste.anio.astype(str),
                "INEC (%)": contraste.inec_pct.map(lambda v: numero(v, 4)),
                "Banco Mundial (%)": contraste.banco_mundial_pct.map(lambda v: numero(v, 4)),
                "Diferencia (puntos)": contraste.diferencia_pp.map(lambda v: numero(abs(v), 4)),
            }
        )
    )

    st.subheader("Alertas")
    alertas = consultar(
        "SELECT creada_en, nivel, tipo, mensaje FROM analitica.alertas ORDER BY id DESC LIMIT 20"
    )
    if alertas.empty:
        st.success("Sin alertas.", icon="✅")
    else:
        tabla(
            pd.DataFrame(
                {
                    "Fecha": alertas.creada_en.map(fecha),
                    "Nivel": alertas.nivel.map({"error": "❌ Error", "aviso": "⚠️ Aviso"}),
                    "Mensaje": alertas.mensaje,
                }
            ),
        )


st.title("Indicadores económicos de Ecuador")
st.caption("Cada cifra se puede seguir hasta la respuesta original de su fuente.")
try:
    hay_datos = consultar("SELECT EXISTS (SELECT FROM analitica.indicadores) AS si").si[0]
except psycopg.OperationalError:
    st.error(
        "No hay conexión con la base de datos. Revise que el contenedor `postgres` esté activo."
    )
    st.stop()
if not hay_datos:
    st.info("Todavía no hay datos. Active el DAG `indicadores_macro` en Airflow.")
    st.stop()
cifras, revisiones, calidad = st.tabs(["Cifras", "Revisiones", "Calidad y ejecuciones"])
with cifras:
    vista_cifras()
with revisiones:
    vista_revisiones()
with calidad:
    vista_calidad()
