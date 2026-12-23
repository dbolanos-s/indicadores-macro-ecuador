CREATE VIEW analitica.indicadores AS
SELECT o.indicador, i.nombre, i.unidad, i.frecuencia, i.descripcion,
       o.fuente, f.nombre AS fuente_nombre, f.licencia, f.atribucion, f.url AS fuente_url,
       o.periodo, extract(year FROM o.periodo)::int AS anio,
       CASE i.frecuencia WHEN 'anual' THEN to_char(o.periodo, 'YYYY')
                         ELSE to_char(o.periodo, 'YYYY-MM') END AS periodo_texto,
       o.valor, o.publicada_en, c.consultada_en, o.cargada_en
FROM nucleo.observacion o
JOIN nucleo.indicador i ON i.codigo = o.indicador
JOIN nucleo.fuente f ON f.codigo = o.fuente
JOIN operacion.consulta c ON c.id = o.consulta_id;

-- De dónde salió cada cifra vigente.
CREATE VIEW analitica.trazabilidad AS
SELECT o.indicador, o.periodo, o.fuente, o.valor, o.valor_texto, o.ubicacion, o.publicada_en,
       c.id AS consulta_id, c.url, c.consultada_en, c.estado_http, c.ruta, c.sha256, c.bytes,
       e.clave AS ejecucion
FROM nucleo.observacion o
JOIN operacion.consulta c ON c.id = o.consulta_id
JOIN operacion.ejecucion e ON e.id = c.ejecucion_id;

-- Todas las versiones, comparadas con la anterior.
CREATE VIEW analitica.versiones AS
WITH v AS (
    SELECT v.*, c.modalidad, c.ruta, c.sha256, c.url, c.consultada_en,
           lag(v.valor) OVER orden AS valor_anterior
    FROM nucleo.version_observacion v
    JOIN operacion.consulta c ON c.id = v.consulta_id
    WINDOW orden AS (PARTITION BY v.indicador, v.periodo, v.fuente
                     ORDER BY v.publicada_en, c.consultada_en, v.id)
)
SELECT v.indicador, i.nombre, i.unidad, i.frecuencia, v.fuente, v.periodo,
       CASE i.frecuencia WHEN 'anual' THEN to_char(v.periodo, 'YYYY')
                         ELSE to_char(v.periodo, 'YYYY-MM') END AS periodo_texto,
       row_number() OVER (PARTITION BY v.indicador, v.periodo, v.fuente
                          ORDER BY v.publicada_en, v.consultada_en, v.id) AS version,
       v.valor, v.valor_anterior, v.valor - v.valor_anterior AS cambio,
       100 * (v.valor - v.valor_anterior) / nullif(abs(v.valor_anterior), 0) AS cambio_relativo_pct,
       v.publicada_en, v.consultada_en, v.modalidad, v.url, v.ruta, v.sha256, v.ubicacion,
       v.valor_texto
FROM v
JOIN nucleo.indicador i ON i.codigo = v.indicador
-- Si el historial se carga después del valor vigente, puede quedar una versión igual a la previa.
WHERE v.valor_anterior IS NULL OR nucleo.difiere(v.valor, v.valor_anterior);

CREATE VIEW analitica.revisiones AS
SELECT * FROM analitica.versiones WHERE valor_anterior IS NOT NULL;

CREATE VIEW analitica.rechazos AS
SELECT r.id, r.fuente, r.indicador, i.nombre, r.periodo_texto, r.valor_texto, r.motivo, r.detalle,
       r.ubicacion, p.consultada_en AS visto_primero, u.consultada_en AS visto_ultimo,
       u.ruta, u.sha256
FROM operacion.rechazo r
LEFT JOIN nucleo.indicador i ON i.codigo = r.indicador
JOIN operacion.consulta p ON p.id = r.primera_consulta
JOIN operacion.consulta u ON u.id = r.ultima_consulta;

CREATE VIEW analitica.ejecuciones AS
SELECT id, clave, proceso, iniciada, terminada, estado,
       round(extract(epoch FROM terminada - iniciada)::numeric, 1) AS segundos, resumen
FROM operacion.ejecucion;

CREATE VIEW analitica.alertas AS
SELECT id, creada_en, ejecucion, nivel, tipo, mensaje, enviada FROM operacion.alerta;

-- Contraste entre fuentes: la inflación anual promedio calculada con el índice del INEC
-- frente a la que publica el Banco Mundial. Solo compara años con los 12 meses cargados.
CREATE VIEW analitica.contraste_inflacion AS
WITH promedio AS (
    SELECT extract(year FROM periodo)::int AS anio, avg(valor) AS indice
    FROM nucleo.observacion
    WHERE indicador = 'IPC_NACIONAL_JUL25_JUN26'
    GROUP BY 1 HAVING count(*) = 12
), inec AS (
    SELECT a.anio, 100 * (a.indice / b.indice - 1) AS valor
    FROM promedio a JOIN promedio b ON b.anio = a.anio - 1
)
SELECT inec.anio, inec.valor AS inec_pct, bm.valor AS banco_mundial_pct,
       bm.valor - inec.valor AS diferencia_pp
FROM inec
JOIN nucleo.observacion bm
  ON bm.indicador = 'FP.CPI.TOTL.ZG' AND extract(year FROM bm.periodo) = inec.anio;

-- El tablero y Power BI entran con un rol que solo lee estas vistas.
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'lector_bi') THEN
        GRANT USAGE ON SCHEMA analitica TO lector_bi;
        GRANT SELECT ON ALL TABLES IN SCHEMA analitica TO lector_bi;
    END IF;
END $$;
