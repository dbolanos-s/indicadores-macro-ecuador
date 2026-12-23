#!/bin/bash
# Se ejecuta una sola vez, al crear el volumen. Una base para Airflow, otra para los datos
# y otra para las pruebas, cada una con su usuario.
set -euo pipefail
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" \
  -v af="$AIRFLOW_DB_PASSWORD" -v ma="$MACRO_DB_PASSWORD" -v le="$LECTOR_DB_PASSWORD" <<'SQL'
CREATE ROLE airflow LOGIN PASSWORD :'af';
CREATE ROLE macro LOGIN PASSWORD :'ma';
CREATE ROLE lector_bi LOGIN PASSWORD :'le';
ALTER ROLE lector_bi SET default_transaction_read_only = on;
ALTER ROLE lector_bi SET statement_timeout = '30s';
CREATE DATABASE airflow OWNER airflow;
CREATE DATABASE macro OWNER macro;
CREATE DATABASE macro_test OWNER macro;
REVOKE CONNECT ON DATABASE airflow, macro, macro_test FROM PUBLIC;
GRANT CONNECT ON DATABASE macro TO lector_bi;
SQL
