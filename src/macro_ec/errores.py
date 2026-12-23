"""Errores del pipeline. La clase decide si vale la pena reintentar."""


class ErrorPipeline(Exception):
    """Base de los errores previstos."""


class FuenteNoDisponible(ErrorPipeline):
    """La fuente no respondió o está saturada. Es temporal: se reintenta."""


class ErrorPermanente(ErrorPipeline):
    """Repetir la misma petición daría el mismo error."""


class ErrorFormato(ErrorPermanente):
    """La respuesta llegó, pero su estructura no es la esperada. No se carga nada."""


class ErrorIntegridad(ErrorPermanente):
    """Un original guardado no coincide con su huella o con el valor cargado."""
