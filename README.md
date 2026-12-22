# Indicadores macroeconómicos de Ecuador

Proceso automático que extrae indicadores económicos de fuentes públicas, los valida, los guarda en PostgreSQL y los muestra en un tablero de Power BI.

> **Estado: en desarrollo.** Este documento es el plan.

## Problema

Los datos económicos están repartidos en varios sitios y formatos. Copiarlos a mano toma tiempo y hace difícil saber de dónde salió una cifra o si ya cambió.

## Alcance de la primera versión

Empieza con una sola fuente estable y añade las demás cuando el flujo funcione.

| Fuente | Indicadores | Acceso |
|---|---|---|
| [Banco Mundial](https://api.worldbank.org/v2/country/ECU/indicator/FP.CPI.TOTL.ZG?format=json) | Inflación, PIB, desempleo (anual) | API pública, sin clave |
| [INEC](https://www.ecuadorencifras.gob.ec/indice-de-precios-al-consumidor/) | Índice de precios al consumidor | Archivos descargables, por revisar |
| [Banco Central del Ecuador](https://www.bce.fin.ec/) | Riesgo país, tasas de interés | Por revisar |

## Tecnologías previstas

Python, pandas, SQL, PostgreSQL, Docker, GitHub Actions y Power BI.

## Flujo

```text
Fuente pública ──► Extracción ──► Validación ──► PostgreSQL ──► Power BI
                       │               │
                 copia original   registros rechazados
```

**Reglas del proceso**

- Se guarda la respuesta original con la fecha de consulta.
- Cada valor conserva su fuente, período y unidad.
- Repetir la carga no duplica datos: la clave es indicador + período + fuente.
- Los valores vacíos o fuera de rango se separan con el motivo. No se corrigen en silencio.

## Plan de trabajo

- [ ] Extraer un indicador del Banco Mundial y guardar la respuesta original
- [ ] Diseñar las tablas y la clave que evita duplicados
- [ ] Escribir las validaciones y sus pruebas con pytest
- [ ] Levantar PostgreSQL con Docker Compose
- [ ] Programar la carga con GitHub Actions
- [ ] Añadir una segunda fuente (INEC o Banco Central)
- [ ] Crear el tablero en Power BI
- [ ] Redactar un informe de una página con los hallazgos y sus límites

## Terminado cuando

- Ejecutar el proceso dos veces deja el mismo número de registros.
- Los datos inválidos quedan registrados con su motivo.
- Cada cifra del tablero se puede rastrear hasta su fuente.

## Autora

Doménica Bolaños · [github.com/dbolanos-s](https://github.com/dbolanos-s)
