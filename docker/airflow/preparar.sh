#!/bin/bash
# Deja listas las dos bases y la contraseña de admin. Se puede repetir sin daño.
set -euo pipefail
airflow db migrate
macro-ec migrar
python - <<'PY'
import json, os
ruta = os.environ["AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_PASSWORDS_FILE"]
with open(ruta, "w") as f:
    json.dump({"admin": os.environ["AIRFLOW_ADMIN_PASSWORD"]}, f)
PY
