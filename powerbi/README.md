# Conexión con Power BI (ampliación opcional)

> **No forma parte de esta versión y no se ha comprobado.** El usuario de solo lectura y las vistas se probaron con SQL. La conexión desde Power BI Desktop y las medidas DAX de esta página todavía no se han ejecutado.

## Conectarse

1. Con los contenedores activos, abra [indicadores-macro.pbids](indicadores-macro.pbids). Power BI Desktop ya recibe el servidor (`127.0.0.1:5434`) y la base (`macro`).
2. En la ventana de credenciales elija **Base de datos**. Usuario: `lector_bi`. Contraseña: el valor de `LECTOR_DB_PASSWORD` en su archivo `.env`.
3. Si avisa de que la conexión no está cifrada, acéptelo: el servidor solo escucha en este equipo.
4. Marque las vistas del esquema `analitica`:

| Vista | Contenido |
|---|---|
| `indicadores` | Valor vigente por indicador, período y fuente |
| `revisiones` | Valor anterior, valor nuevo y cambio relativo |
| `trazabilidad` | Dirección, fecha de consulta, huella y posición de cada cifra |
| `rechazos` | Registros apartados y su motivo |
| `ejecuciones` | Estado y duración de cada ejecución |
| `contraste_inflacion` | Inflación anual según el INEC y según el Banco Mundial |

Las columnas `ubicacion` y `resumen` son JSON. Si Power BI no las admite, quítelas en Power Query.

## Medidas sugeridas

```dax
Último valor =
VAR UltimoPeriodo = MAX ( indicadores[periodo] )
RETURN CALCULATE ( MAX ( indicadores[valor] ), indicadores[periodo] = UltimoPeriodo )

Revisiones notables =
CALCULATE ( COUNTROWS ( revisiones ), ABS ( revisiones[cambio_relativo_pct] ) >= 0.1 )
```

Use siempre un filtro de un solo indicador: no tiene sentido sumar un índice con un porcentaje.
