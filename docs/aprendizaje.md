# Guía de aprendizaje

Para cada hito: qué se hizo, por qué, qué leer, qué le pueden preguntar y un ejercicio. Responda primero en voz alta y después compare.

**El proyecto en 30 segundos:** «Es un pipeline que carga indicadores de Ecuador desde una API y un archivo. Airflow lo orquesta y PostgreSQL guarda los datos. Dos cosas lo distinguen: cada cifra se comprueba contra el archivo original y se guarda el historial cuando la fuente la corrige».

---

## Hito 1. Plan y elección de fuentes

**Qué se hizo.** Se revisó cómo trabajan ALFRED, DBnomics y Our World in Data, se probaron las fuentes y se eligió el elemento diferenciador.

**Por qué.** Abrir los datos antes de diseñar cambió el proyecto. Así se vio que el Banco Mundial publica versiones antiguas, que agrega ruido decimal y que el INEC cambió de formato en julio de 2026.

**Lea:** [plan.md](plan.md).

**Preguntas**

1. *¿Por qué dos fuentes?* Obligan a resolver problemas distintos: una API JSON y un ZIP con CSV pensado para personas. Además, permiten contrastar la inflación.
2. *¿Por qué el INEC y no el Banco Central?* Publica un CSV mensual, con licencia CC BY 4.0 visible y datos desde 1969.
3. *¿Cómo cuida a las fuentes?* Se lanza a mano, hace una petición a la vez, un `User-Agent` que identifica el proyecto y descarga condicional.
4. *¿Qué diferencia hay con descargar un CSV y graficarlo?* Aquí queda registrado de dónde salió cada valor y qué decía antes.

**Tu turno.** Abra en el navegador la dirección del Banco Mundial para `FP.CPI.TOTL.ZG` (está en el tablero, en «Dirección consultada»). Busque el año 2020 y compare el valor con el tablero.

---

## Hito 2. Extracción y validación

**Qué se hizo.** Un cliente HTTP, un módulo por fuente y una validación que separa registros válidos y rechazados.

**Por qué.** Hay dos clases de error. Si cambia la *estructura*, nada de la respuesta es confiable y se detiene todo. Si falla un *valor*, se aparta ese y el resto sigue. El original se guarda antes de leerlo, para tener evidencia si algo falla.

**Lea, en este orden:** [errores.py](../src/macro_ec/errores.py), [validacion.py](../src/macro_ec/validacion.py), [inec.py](../src/macro_ec/fuentes/inec.py), [http.py](../src/macro_ec/http.py) y [test_inec.py](../tests/test_inec.py).

**Preguntas**

1. *¿Qué pasa si el INEC cambia el orden de las columnas?* `inec.py` compara el encabezado con el esperado y lanza `ErrorFormato`. Sin eso, los valores de febrero se guardarían como enero.
2. *¿Por qué `Decimal` y no `float`?* Para conservar las cifras exactas que publicó la fuente y poder compararlas con el original.
3. *¿Por qué no rellenar los vacíos con un promedio?* Sería inventar un dato. El vacío se registra con su motivo.
4. *¿Cómo prueba una caída sin apagar la fuente?* Con un servidor HTTP local que responde 503 o que se cierra.
5. *¿Qué error real encontró?* El INEC nunca respondía 304. Apache agregaba `-gzip` al ETag al comprimir y después no lo reconocía. Se resolvió pidiendo el ZIP sin compresión.

**Tu turno.** En `catalogo.py`, baje el máximo de `SL.UEM.TOTL.ZS` de 50 a 3 y ejecute `pytest tests/test_validacion.py`. ¿Falla algo? ¿Por qué? Escriba una prueba para el límite del desempleo y restaure el valor.

---

## Hito 3. Carga idempotente e historial

**Qué se hizo.** Dos tablas centrales: `observacion` (el valor vigente) y `version_observacion` (cada valor distinto que publicó la fuente).

**Por qué.** *Idempotente* significa que repetir la operación deja el mismo resultado. Es necesario porque Airflow reintenta: una tarea puede guardar los datos y morir antes de avisar que terminó.

**Lea:** [001_esquema.sql](../src/macro_ec/sql/migraciones/001_esquema.sql), [cargar.sql](../src/macro_ec/sql/cargar.sql), [trazabilidad.py](../src/macro_ec/trazabilidad.py) y [test_carga.py](../tests/test_carga.py).

**Preguntas**

1. *¿Cómo garantiza que no haya duplicados?* Con la clave primaria (indicador, período, fuente) y `INSERT … ON CONFLICT DO UPDATE`. Aunque el código falle, la base lo impide.
2. *¿Qué ocurre si llega una respuesta antigua después de una nueva?* El `WHERE` del `ON CONFLICT` compara fechas y no pisa el valor vigente. La versión antigua entra en su lugar del historial.
3. *¿Cómo distingue una revisión del ruido decimal?* `nucleo.difiere` exige una diferencia relativa mayor que 1 en 10⁹.
4. *¿Para qué usa `lag()`?* Para comparar cada versión con la anterior del mismo indicador y período, sin unir la tabla consigo misma.
5. *¿Para qué sirve el SHA-256?* Para detectar si el archivo guardado cambió. No prueba que la fuente tenga razón.

**Tu turno.** Escriba una consulta sobre `analitica.revisiones` que devuelva, por indicador, el período con mayor cambio relativo. Pista: `DISTINCT ON` o `row_number()`.

---

## Hito 4. Orquestación con Airflow

**Qué se hizo.** Un DAG principal con dos ramas independientes y otro manual para el historial. Airflow 3.4.1 corre con `LocalExecutor`, sin Celery ni Redis.

**Por qué.** El DAG solo decide orden, reintentos y avisos. La lógica está en `macro_ec`, que se prueba sin Airflow. Entre tareas pasa un identificador, no los datos.

**Lea:** [indicadores_macro.py](../dags/indicadores_macro.py), [comun.py](../dags/comun.py), [compose.yaml](../compose.yaml) y [test_dags.py](../tests/test_dags.py).

**Preguntas**

1. *¿Por qué Airflow y no cron?* Cron lanza un comando. Airflow añade dependencias, reintentos por tarea, historial y alertas. Para un solo script, cron bastaría. En esta demostración el DAG se lanza a mano; `PROGRAMACION` activa el horario semanal.
2. *¿Qué hace `trigger_rule="all_done"`?* Ejecuta `comprobar` y `cerrar` aunque una rama falle. `cerrar` lanza un error si falta una fuente, para que Airflow no muestre en verde una ejecución incompleta.
3. *¿Todos los errores se reintentan?* No. Un 503 sí. Un cambio de formato usa `AirflowFailException` y falla de inmediato.
4. *¿Por qué `LocalExecutor`?* Hay pocas tareas y una sola máquina. Celery reparte trabajo entre varias y exige un intermediario como Redis.
5. *¿Qué cambiaría en producción?* El gestor de usuarios, el lugar de los secretos y de los originales, las copias de seguridad y la cantidad de réplicas.

**Tu turno.** Simule una caída. Ponga `BM_API=http://airflow-api:9/v2` y `REINTENTO_SEGUNDOS=2` en `.env`, ejecute `docker compose up -d` y lance el DAG. Antes de mirar, prediga el estado de cada tarea. Al terminar, restaure `.env` y repita `docker compose up -d`.

---

## Hito 5. Tablero y Power BI

**Qué se hizo.** Un tablero en Streamlit que muestra cada cifra, la comprueba y enseña el fragmento original. También un usuario de solo lectura y vistas para Power BI.

**Por qué.** El tablero vuelve a abrir el archivo en lugar de decir «confíe en mí». Las vistas separan el modelo interno de lo que consumen otras herramientas.

**Lea:** [app.py](../tablero/app.py), [002_vistas.sql](../src/macro_ec/sql/migraciones/002_vistas.sql) y [powerbi/README.md](../powerbi/README.md).

**Preguntas**

1. *¿Por qué un usuario aparte?* Por mínimo privilegio: `lector_bi` solo lee el esquema `analitica`. No puede escribir ni ver las tablas internas.
2. *¿Por qué el gráfico de revisiones tiene forma de escalera?* Un valor sigue vigente hasta que se publica otro. Una línea inclinada sugeriría un cambio gradual.
3. *¿La coincidencia entre INEC y Banco Mundial valida el dato?* Muestra que el cálculo y la carga son coherentes. No es una confirmación independiente.
4. *¿Usa Power BI?* No. El tablero es de Streamlit. Las vistas permitirían conectarlo como ampliación.

**Tu turno.** Agregue a la pestaña «Calidad y ejecuciones» un filtro por motivo de rechazo. Compruebe que la cuenta coincide con una consulta a `analitica.rechazos`.

---

## Hito 6. Documentación y medición

**Qué se hizo.** El README, las capturas y una tabla de mediciones con sus límites.

**Por qué.** Un número sin método no se puede defender.

**Lea:** [README.md](../README.md), sección «Mediciones».

**Preguntas**

1. *¿Qué tan confiable es?* Hay seis ejecuciones correctas en dos días. Es una prueba de funcionamiento, no de estabilidad a largo plazo.
2. *¿Qué falla sigue sin cubrir?* Que la fuente publique un valor equivocado pero plausible. Se notaría solo si después lo corrige.
3. *¿Qué haría después?* Sumar el Banco Central y activar la programación para acumular semanas de ejecuciones.

**Tu turno.** Agregue el indicador `NY.GDP.PCAP.CD` (PIB per cápita) en `catalogo.py`. Decida un rango razonable, reconstruya con `docker compose up -d --build`, ejecute el DAG y rastree un valor. ¿Cuántos archivos tuvo que tocar?
