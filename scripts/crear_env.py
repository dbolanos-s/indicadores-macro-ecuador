"""Crea .env a partir de .env.example con contraseñas aleatorias. No pisa uno existente."""

import base64
import os
import re
import secrets
import sys
from pathlib import Path

raiz = Path(__file__).resolve().parent.parent
destino = raiz / ".env"
if destino.exists():
    sys.exit(".env ya existe; no se modificó.")


def valor(m: re.Match) -> str:
    if m[1] == "AIRFLOW_FERNET_KEY":  # exige 32 bytes en base64
        return f"{m[1]}={base64.urlsafe_b64encode(os.urandom(32)).decode()}"
    return f"{m[1]}={secrets.token_hex(24)}"  # hexadecimal: no hay que escaparlo en una URL


texto = (raiz / ".env.example").read_text(encoding="utf-8")
destino.write_text(re.sub(r"^(\w+)=cambiar$", valor, texto, flags=re.M), encoding="utf-8")
print("Se creó .env con contraseñas aleatorias.")
