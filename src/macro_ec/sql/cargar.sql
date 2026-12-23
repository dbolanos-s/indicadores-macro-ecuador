-- Carga los registros validados de una consulta. Se ejecuta en una transacción.
-- Parámetro: %(consulta)s

CREATE TEMP TABLE lote ON COMMIT DROP AS
SELECT r.*, c.fuente, c.consultada_en
FROM preparacion.registro r
JOIN operacion.consulta c ON c.id = r.consulta_id
WHERE r.consulta_id = %(consulta)s;

-- La versión más reciente de cada período dentro del lote.
CREATE TEMP TABLE ultimo ON COMMIT DROP AS
SELECT DISTINCT ON (indicador, periodo, fuente) *
FROM lote
ORDER BY indicador, periodo, fuente, publicada_en DESC;

-- Se cuenta antes de escribir, comparando con lo que ya había.
CREATE TEMP TABLE conteo ON COMMIT DROP AS
SELECT count(*) FILTER (WHERE o.valor IS NULL) AS nuevas,
       count(*) FILTER (WHERE u.mas_reciente AND nucleo.difiere(u.valor, o.valor)) AS revisadas,
       count(*) FILTER (WHERE o.valor IS NOT NULL
                        AND NOT (u.mas_reciente AND nucleo.difiere(u.valor, o.valor))) AS sin_cambio
FROM (
    SELECT u.*, (u.publicada_en, u.consultada_en) > (o.publicada_en, c.consultada_en) AS mas_reciente
    FROM ultimo u
    LEFT JOIN nucleo.observacion o USING (indicador, periodo, fuente)
    LEFT JOIN operacion.consulta c ON c.id = o.consulta_id
) u
LEFT JOIN nucleo.observacion o USING (indicador, periodo, fuente);

-- Inserta o actualiza el valor vigente. Una respuesta antigua no pisa a una más nueva.
INSERT INTO nucleo.observacion AS o
    (indicador, periodo, fuente, valor, valor_texto, publicada_en, consulta_id, ubicacion)
SELECT indicador, periodo, fuente, valor, valor_texto, publicada_en, consulta_id, ubicacion
FROM ultimo
ON CONFLICT (indicador, periodo, fuente) DO UPDATE SET
    valor = excluded.valor,
    valor_texto = excluded.valor_texto,
    publicada_en = excluded.publicada_en,
    consulta_id = excluded.consulta_id,
    ubicacion = excluded.ubicacion
WHERE (excluded.publicada_en, (SELECT consultada_en FROM operacion.consulta WHERE id = excluded.consulta_id))
    > (o.publicada_en, (SELECT consultada_en FROM operacion.consulta WHERE id = o.consulta_id));

-- Añade una versión solo si el valor difiere del inmediatamente anterior en el tiempo.
WITH todas AS (
    SELECT indicador, periodo, fuente, valor, publicada_en, consultada_en, consulta_id,
           true AS del_lote
    FROM lote
    UNION ALL
    SELECT v.indicador, v.periodo, v.fuente, v.valor, v.publicada_en, c.consultada_en, v.consulta_id,
           false
    FROM nucleo.version_observacion v
    JOIN operacion.consulta c ON c.id = v.consulta_id
    WHERE v.consulta_id <> %(consulta)s
      AND (v.indicador, v.periodo, v.fuente) IN (SELECT indicador, periodo, fuente FROM ultimo)
), comparadas AS (
    SELECT *, lag(valor) OVER (PARTITION BY indicador, periodo, fuente
                               ORDER BY publicada_en, consultada_en) AS previo
    FROM todas
)
INSERT INTO nucleo.version_observacion
    (indicador, periodo, fuente, valor, valor_texto, publicada_en, consulta_id, ubicacion)
SELECT l.indicador, l.periodo, l.fuente, l.valor, l.valor_texto, l.publicada_en, l.consulta_id,
       l.ubicacion
FROM comparadas c
JOIN lote l USING (indicador, periodo, fuente, publicada_en, consulta_id)
WHERE c.del_lote AND (c.previo IS NULL OR nucleo.difiere(c.valor, c.previo))
ORDER BY l.publicada_en
ON CONFLICT (indicador, periodo, fuente, publicada_en, consulta_id) DO NOTHING;
