# La variante slim trae Airflow sin los proveedores que aquí no se usan.
FROM apache/airflow:slim-3.4.1-python3.13

# El archivo de restricciones fija las versiones probadas por el proyecto Airflow.
ARG RESTRICCIONES=https://raw.githubusercontent.com/apache/airflow/constraints-3.4.1/constraints-3.13.txt
RUN pip install --no-cache-dir --constraint "${RESTRICCIONES}" \
      "apache-airflow==${AIRFLOW_VERSION}" apache-airflow-providers-postgres "psycopg[binary]" pytest

COPY --chown=airflow:0 pyproject.toml /opt/macro/
COPY --chown=airflow:0 src /opt/macro/src
RUN pip install --no-cache-dir --no-deps /opt/macro \
 && mkdir -p /opt/airflow/auth /opt/airflow/datos && chmod -R g+rwX /opt/airflow/auth /opt/airflow/datos

COPY docker/airflow/preparar.sh /preparar.sh
