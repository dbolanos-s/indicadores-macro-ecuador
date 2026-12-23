# Indicadores macroeconómicos de Ecuador

Proceso que extrae indicadores del Banco Mundial y del INEC, los valida y los carga en PostgreSQL. **Cada cifra se puede comprobar contra la respuesta original, y se ve cuándo la fuente la cambió.**

> **Estado:** primera versión completa. Es una demostración local con datos reales: corre solo cuando se lanza y no usa servicios de pago.

![Tablero: valor, comprobación y fragmento del archivo original](docs/capturas/tablero-cifras.png)

## Por qué existe

Las cifras económicas cambian después de publicadas. El Banco Mundial informó para el PIB de Ecuador de 2020 primero 98 808 millones de USD, luego 99 291 y desde julio de 2024, 95 865. Quien copió el dato a mano no se entera.

![Revisiones del PIB de 2020](docs/capturas/tablero-revisiones.png)

## Cómo funciona

```text
Banco Mundial (JSON) ─┐
                      ├─► extraer ─► validar ─► cargar ─► comprobar ─► cerrar
INEC (ZIP de CSV) ────┘      │          │          │
                       copia original  rechazos  PostgreSQL ─► tablero
                       con SHA-256     + motivo  valor vigente + versiones
```

| Regla | Cómo se cumple |
|---|---|
| Repetir la carga no duplica | Clave primaria: indicador + período + fuente |
| Una revisión no borra el valor anterior | Cada valor distinto queda en `nucleo.version_observacion` |
| Nada se corrige en silencio | Lo inválido va a `operacion.rechazo` con su motivo |
| Si cambia el formato, no se carga | La estructura se valida antes que los datos, y el original queda guardado |
| Si una fuente cae, la otra se carga | Son ramas independientes. La ejecución termina como «parcial» y avisa |
| No se sobrecarga a las fuentes | Una petición a la vez, con pausa, y descarga condicional |

| Fuente | Indicadores | Licencia |
|---|---|---|
| [Banco Mundial](https://data.worldbank.org/country/ecuador) | Inflación, PIB, crecimiento del PIB y desempleo (anuales) | CC BY 4.0 |
| [INEC](https://www.ecuadorencifras.gob.ec/indice-de-precios-al-consumidor-ipc/) | IPC nacional, inflación mensual e inflación anual (mensuales, desde 1969) | CC BY 4.0 |

**Tecnologías:** Python, SQL, PostgreSQL 17, Apache Airflow 3.4.1, Docker Compose, Streamlit y pytest.

## Ejecutarlo

Necesita Docker con Compose, Python 3.12 o posterior y unos 2 GB de memoria libres. En Linux, cambie `AIRFLOW_UID` en `.env` por el resultado de `id -u`.

1. Cree el archivo `.env` con contraseñas aleatorias:

   ```powershell
   python scripts/crear_env.py
   ```

2. Levante los servicios. La primera vez descarga y construye las imágenes:

   ```powershell
   docker compose up -d --build
   ```

3. Lance la carga:

   ```powershell
   docker compose exec airflow-scheduler airflow dags trigger indicadores_macro
   ```

4. Cargue el historial de revisiones del Banco Mundial (una sola vez):

   ```powershell
   docker compose exec airflow-scheduler airflow dags trigger historial_banco_mundial
   ```

| Servicio | Dirección | Acceso |
|---|---|---|
| Tablero | <http://localhost:8502> | Sin contraseña |
| Airflow | <http://localhost:8081> | `admin` y `AIRFLOW_ADMIN_PASSWORD` de `.env` |
| PostgreSQL | `127.0.0.1:5434`, base `macro` | `lector_bi` y `LECTOR_DB_PASSWORD` (solo lectura) |

Todo escucha solo en este equipo. Los puertos se cambian en `.env`. Los contenedores no se reinician al abrir Docker: para volver a usarlos, repita `docker compose up -d`.

Para detenerlo sin perder datos:

```powershell
docker compose down
```

### Comprobar que no duplica

Lance otra ejecución y mire «Nuevas» en la pestaña **Calidad y ejecuciones**: debe decir 0.

```powershell
docker compose exec airflow-scheduler airflow dags trigger indicadores_macro
```

### Rastrear una cifra desde la terminal

```powershell
docker compose exec airflow-scheduler macro-ec trazar NY.GDP.MKTP.CD 2020
```

## Orquestación

El DAG se lanza a mano. Un error temporal se reintenta tres veces, con esperas crecientes. Un cambio de formato falla de inmediato, porque repetir la petición no lo arregla.

![DAG principal en Airflow, cuando tenía activa la programación semanal](docs/capturas/airflow-dag.png)

Las alertas quedan en la base y en el tablero. Esta es una caída simulada del Banco Mundial: el INEC se cargó igual.

![Ejecución con el Banco Mundial caído](docs/capturas/airflow-fuente-caida.png)

### Activar la programación semanal (opcional)

1. En `.env`, escriba `PROGRAMACION=0 7 * * 1` (lunes a las 07:00 de Guayaquil).
2. Aplique el cambio con `docker compose up -d`. Airflow puede lanzar enseguida la ejecución semanal más reciente.

Solo corre si Docker y los contenedores están activos a esa hora. Para volver al modo manual, deje `PROGRAMACION=` vacío y repita el paso 2.

Esta instalación es para uso local. Usa el gestor de usuarios simple de Airflow, que su documentación reserva para desarrollo y pruebas.

## Pruebas

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -e ".[dev,tablero]"
```

```powershell
$env:TEST_DATABASE_URL = "postgresql://macro:" + ((Select-String '^MACRO_DB_PASSWORD=(.+)' .env).Matches.Groups[1].Value) + "@127.0.0.1:5434/macro_test"
```

```powershell
.venv\Scripts\python -m pytest
```

Las pruebas usan respuestas reales guardadas y un servidor local, así que no consultan las fuentes. Vacían la base `macro_test`, nunca `macro`. Sin `TEST_DATABASE_URL`, las de PostgreSQL se omiten.

Las pruebas de los DAG corren dentro del contenedor, porque Airflow no funciona en Windows:

```powershell
docker run --rm -v "${PWD}:/repo:ro" -w /repo indicadores-macro-airflow:3.4.1 bash -c "pytest -q -p no:cacheprovider tests/test_dags.py"
```

## Mediciones

Mediciones del 22 y 23 de diciembre de 2026 en un portátil con Windows 11, con otros contenedores activos.

| Medida | Resultado |
|---|---|
| Cifras cargadas | 2304, todas iguales a su original |
| Segunda ejecución | 0 nuevas, 0 duplicadas |
| Ejecuciones correctas del DAG principal | 6 de 6 con las fuentes disponibles; 1 parcial con la caída simulada |
| Duración de esas 6 ejecuciones | Entre 26 y 65 segundos |
| Registros rechazados | 32, todos vacíos en la fuente |
| Revisiones del Banco Mundial desde 2015 | 538; 311 de ellas cambian el valor en 0,1 % o más |
| Diferencia máxima entre la inflación anual del INEC y la del Banco Mundial | 0,0004 puntos (1970–2025) |
| Memoria en reposo | Alrededor de 1,1 GB entre los cinco contenedores |
| Reproducción | Copia limpia del repositorio, con estos pasos: mismas 2304 cifras y 538 revisiones |
| Pruebas | 68: 63 en Python y PostgreSQL, 5 de los DAG |

Las ejecuciones son de dos días: prueban que funciona, no su estabilidad a largo plazo. La integración continua corre solo en *pull requests* y en `main`, sin horario.

## Posibles ampliaciones

No forman parte de esta versión.

- **Power BI:** hay vistas, un usuario de solo lectura y una [guía de conexión](powerbi/README.md) sin comprobar.
- **Avisos en Slack, Discord, Teams o n8n:** con `ALERTA_WEBHOOK_URL`. El envío se probó solo contra un servidor local.
- **Banco Central del Ecuador** como tercera fuente.

## Límites de los datos

- El desempleo es una **estimación modelada de la OIT**, no la tasa oficial del INEC.
- Las versiones históricas del Banco Mundial indican el mes, no el día.
- El IPC del INEC cambió de base en julio de 2026. El índice con base 2014 no se compara con el actual.
- El INEC no ofrece versiones antiguas. Sus revisiones se registran desde la primera ejecución.
- Los rangos detectan errores de formato o de unidad. No prueban que una cifra sea correcta.

## Estructura

| Carpeta | Contenido |
|---|---|
| `src/macro_ec` | Lógica del pipeline, sin dependencia de Airflow |
| `src/macro_ec/sql` | Migraciones, carga y vistas |
| `dags` | DAG principal y DAG del historial |
| `tablero` | Tablero en Streamlit |
| `tests` | Pruebas y respuestas reales de ejemplo |
| `docs` | [Plan y benchmarking](docs/plan.md) y [guía de aprendizaje](docs/aprendizaje.md) |

## Atribución

Datos de *The World Bank: World Development Indicators* y del *Instituto Nacional de Estadística y Censos (INEC): Índice de Precios al Consumidor*, ambos con licencia CC BY 4.0. Este proyecto no está avalado por ninguna de las dos instituciones.

## Autora

Doménica Bolaños · [github.com/dbolanos-s](https://github.com/dbolanos-s)
