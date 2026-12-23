# Plan del proyecto

Fecha: 22 de diciembre de 2026. Ajuste del 23: por ser una demostración, la carga se lanza a mano y la programación semanal es opcional.

## Problema y objetivo

Las cifras económicas de Ecuador están en varios sitios, con formatos distintos, y **cambian después de publicadas**. Quien copia un dato a mano no puede responder dos preguntas: de dónde salió y si la fuente lo corrigió después.

El objetivo es un proceso programado que extrae, valida y carga esas cifras en PostgreSQL y responde ambas preguntas para cada valor.

## Qué hacen los proyectos reales

| Proyecto | Qué hace bien | Qué se toma de ahí |
|---|---|---|
| [ALFRED](https://alfred.stlouisfed.org/help) (Reserva Federal de San Luis) | Guarda las versiones («vintages») de cada serie, tal como se conocían en una fecha pasada. Se centra en datos de EE. UU. | Historial de revisiones con la fecha en que la fuente publicó cada valor |
| [DBnomics](https://docs.db.nomics.world/fetchers/) | Un extractor por proveedor. Separa los datos de origen de los convertidos y archiva los cambios | Un módulo por fuente y dos etapas: respuesta original y datos normalizados |
| [ETL de Our World in Data](https://docs.owid.io/projects/etl/architecture/design/phases/) | Guarda una copia del archivo original en un momento dado y versiona los pasos | La copia original no se modifica y se identifica por su huella |
| [Indicators API del Banco Mundial](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation) | API abierta y sin clave. La consulta habitual entrega solo el valor vigente | Fuente principal. Su base «WDI Database Archives» (fuente 57) sirve para recuperar revisiones reales |

En las páginas consultadas de estos proyectos no se describe un enlace desde una cifra concreta hasta su posición en el archivo original. No es prueba de que no exista.

## Elemento diferenciador

**Cada cifra se puede comprobar contra la respuesta original, y se ve cuándo la fuente la cambió.**

1. *Rastreo hasta la celda.* Cada valor guarda la consulta que lo trajo, la huella SHA-256 del archivo y su posición exacta: la ruta dentro del JSON, o el archivo, la fila y la columna dentro del ZIP. El tablero vuelve a abrir el original, recalcula la huella y compara.
2. *Revisiones reales.* El historial no parte de cero: se cargan las versiones que publicó el Banco Mundial. Por ejemplo, su API devuelve para el PIB de 2020 de Ecuador 98 808 millones de USD en la versión de abril de 2022, 99 291 en la de mayo de 2024 y 95 865 en la de junio de 2025 (consulta del 22-12-2026).

## Fuentes

| | Banco Mundial | INEC |
|---|---|---|
| Datos | Inflación anual, PIB, crecimiento del PIB, desempleo (estimación modelada de la OIT) | IPC nacional: índice, variación mensual y variación anual |
| Frecuencia | Anual | Mensual, desde 1969 |
| Acceso | API JSON sin clave | ZIP de archivos CSV enlazado en la página del IPC |
| Licencia | [CC BY 4.0](https://datacatalog.worldbank.org/public-licenses) por defecto | [CC BY 4.0](https://www.ecuadorencifras.gob.ec/indice-de-precios-al-consumidor-ipc/), según el pie de la página |
| Límite de uso | No se encontró uno publicado | `robots.txt` solo excluye `/wp-admin/` |

**Por qué el INEC y no el Banco Central:** publica un CSV mensual estable, con licencia visible y una serie larga. El Banco Central queda para una versión posterior.

**Cuidado con las fuentes:** una ejecución por semana, una petición a la vez con pausa, un `User-Agent` que identifica el proyecto y descarga condicional (`If-None-Match`) para no bajar el ZIP del INEC si no cambió.

**Lo observado al revisar los archivos del INEC**

- En julio de 2026 cambiaron el formato, los nombres y la base del índice (de 2014 a julio 2025 – junio 2026). El valor del índice con una base no se compara con el de otra. Por eso la base se valida y forma parte del código del indicador.
- Entre los archivos de julio y noviembre de 2026 no cambió ningún valor pasado.

## Arquitectura

```text
                     Apache Airflow (semanal, reintentos, alertas)
                                      │
Banco Mundial (JSON) ─┐               ▼
                      ├─► extraer ─► validar ─► cargar ─► comprobar ─► cerrar
INEC (ZIP de CSV) ────┘      │          │          │
                             ▼          ▼          ▼
                      copia original  rechazos   PostgreSQL ─► vistas ─► tablero / Power BI
                      (SHA-256)       + motivo   observación + versiones
```

| Decisión | Motivo | Alternativa descartada |
|---|---|---|
| Lógica en un paquete de Python sin dependencia de Airflow | Se prueba sin levantar el orquestador | Todo el código dentro del DAG |
| Airflow 3.4.1 con `LocalExecutor`, sin Celery, Redis ni *triggerer* | El equipo ejecuta otros contenedores y ninguna tarea es diferible | El Compose oficial, con siete servicios o más |
| Un solo servidor PostgreSQL con dos bases | Menos memoria | Un contenedor por base |
| Las tareas se pasan identificadores, no datos | Cada tarea se puede repetir sola | Datos en XCom |
| Las fuentes son ramas independientes | Si una cae, la otra se carga | Una sola cadena |
| Los originales van en disco y su huella en la base | La base no crece con archivos binarios | `BYTEA` |
| Streamlit para el tablero | Es ligero y usa Python | Un frontend en React |

## Reglas de datos

- **Clave:** indicador + período + fuente.
- **Revisión:** un valor que difiere del anterior en más de 1 parte en 10⁹. El umbral existe porque el Banco Mundial publica el mismo dato con ruido en los últimos decimales (`2.21568764237058` y `2.21568764237062`).
- **Cambio de formato:** si la estructura no es la esperada, no se carga nada de esa respuesta y se avisa.
- **Fila inválida:** se aparta con su motivo y el resto continúa.
- **Valor retirado por la fuente:** se conserva el último valor conocido y se registra.
- **Los rangos** detectan errores de formato o de unidad. No dicen si una cifra es correcta.

## Hitos

1. Plan.
2. Extracción y validación, con pruebas.
3. Carga idempotente e historial.
4. Orquestación con Airflow en Docker.
5. Tablero y conexión para Power BI.
6. Documentación, capturas y medición.

## Fuera de alcance

Predicciones, consejos de inversión, desglose del IPC por ciudad o producto, Banco Central y despliegue en la nube.
