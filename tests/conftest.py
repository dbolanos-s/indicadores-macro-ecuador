import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

DATOS = Path(__file__).parent / "datos"


@pytest.fixture
def datos():
    return lambda nombre: (DATOS / nombre).read_bytes()


class Servidor:
    """Servidor HTTP local. Permite simular caídas sin tocar las fuentes reales."""

    def __init__(self):
        self.rutas: dict[str, tuple[int, bytes, dict]] = {}
        self.peticiones: list[tuple[str, dict]] = []
        self.recibido: list[bytes] = []
        externo = self

        class Manejador(BaseHTTPRequestHandler):
            def do_GET(self):
                externo.peticiones.append((self.path, dict(self.headers)))
                ruta = self.path.split("?")[0]
                estado, cuerpo, cabeceras = externo.rutas.get(ruta, (404, b"", {}))
                etag = cabeceras.get("ETag")
                if etag and "gzip" in self.headers.get("Accept-Encoding", ""):
                    # Igual que Apache: cambia el ETag y luego no lo reconoce.
                    cabeceras = {**cabeceras, "ETag": etag[:-1] + '-gzip"'}
                    etag = None
                if estado == 200 and etag and self.headers.get("If-None-Match") == etag:
                    estado, cuerpo = 304, b""
                self.send_response(estado)
                for k, v in cabeceras.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)

            def do_POST(self):
                externo.recibido.append(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *a):
                pass

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.url = f"http://127.0.0.1:{self._http.server_port}"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def cerrar(self):
        self._http.shutdown()
        self._http.server_close()


@pytest.fixture
def servidor():
    s = Servidor()
    yield s
    s.cerrar()


@pytest.fixture
def url_bd():
    """URL de la base de pruebas. Exige «test» en el nombre porque las pruebas la vacían."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Defina TEST_DATABASE_URL para ejecutar las pruebas con PostgreSQL")
    if "test" not in url.rsplit("/", 1)[-1]:
        pytest.fail("TEST_DATABASE_URL debe apuntar a una base con «test» en el nombre")
    return url
