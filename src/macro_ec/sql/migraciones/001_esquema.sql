-- operacion:   qué hizo el proceso (ejecuciones, consultas, rechazos, alertas)
-- preparacion: registros validados que esperan la carga
-- nucleo:      valores vigentes y sus versiones
-- analitica:   vistas de solo lectura para el tablero y Power BI
CREATE SCHEMA operacion;
CREATE SCHEMA preparacion;
CREATE SCHEMA nucleo;
CREATE SCHEMA analitica;

CREATE TABLE nucleo.fuente (
    codigo     text PRIMARY KEY,
    nombre     text NOT NULL,
    url        text NOT NULL,
    licencia   text NOT NULL,
    atribucion text NOT NULL
);

CREATE TABLE nucleo.indicador (
    codigo      text PRIMARY KEY,
    fuente      text NOT NULL REFERENCES nucleo.fuente,
    nombre      text NOT NULL,
    unidad      text NOT NULL,
    frecuencia  text NOT NULL CHECK (frecuencia IN ('anual', 'mensual')),
    minimo      numeric NOT NULL,
    maximo      numeric NOT NULL,
    descripcion text NOT NULL,
    CHECK (minimo < maximo)
);

CREATE TABLE operacion.ejecucion (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    clave      text NOT NULL UNIQUE,  -- dag_id + run_id: repetir una tarea no crea otra ejecución
    proceso    text NOT NULL,
    iniciada   timestamptz NOT NULL DEFAULT now(),
    terminada  timestamptz,
    estado     text NOT NULL DEFAULT 'en_curso'
               CHECK (estado IN ('en_curso', 'correcta', 'parcial', 'fallida')),
    resumen    jsonb NOT NULL DEFAULT '{}'
);

-- Una fila por petición. Varias pueden apuntar al mismo archivo si la fuente no cambió.
CREATE TABLE operacion.consulta (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ejecucion_id  bigint NOT NULL REFERENCES operacion.ejecucion,
    fuente        text NOT NULL REFERENCES nucleo.fuente,
    recurso       text NOT NULL,
    modalidad     text NOT NULL CHECK (modalidad IN ('vigente', 'historial')),
    url           text NOT NULL,
    consultada_en timestamptz NOT NULL,
    estado_http   int NOT NULL,
    etag          text,
    modificada    text,
    ruta          text NOT NULL,
    sha256        char(64) NOT NULL,
    bytes         bigint NOT NULL,
    leidos        int,
    aceptados     int,
    rechazados    int
);
CREATE INDEX consulta_recurso ON operacion.consulta (fuente, recurso, modalidad, consultada_en DESC);

CREATE TABLE operacion.rechazo (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fuente           text NOT NULL REFERENCES nucleo.fuente,
    indicador        text,
    periodo_texto    text NOT NULL,
    periodo          date,
    valor_texto      text,
    motivo           text NOT NULL,
    detalle          text NOT NULL,
    ubicacion        jsonb NOT NULL,
    primera_consulta bigint NOT NULL REFERENCES operacion.consulta,
    ultima_consulta  bigint NOT NULL REFERENCES operacion.consulta,
    -- El mismo defecto visto en otra ejecución actualiza la fila, no la repite.
    UNIQUE NULLS NOT DISTINCT (fuente, indicador, periodo_texto, valor_texto, motivo)
);

CREATE TABLE operacion.alerta (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    creada_en    timestamptz NOT NULL DEFAULT now(),
    ejecucion    text,
    nivel        text NOT NULL CHECK (nivel IN ('error', 'aviso')),
    tipo         text NOT NULL,
    mensaje      text NOT NULL,
    enviada      boolean NOT NULL DEFAULT false
);

CREATE TABLE preparacion.registro (
    consulta_id  bigint NOT NULL REFERENCES operacion.consulta,
    indicador    text NOT NULL REFERENCES nucleo.indicador,
    periodo      date NOT NULL,
    publicada_en timestamptz NOT NULL,
    valor        numeric NOT NULL,
    valor_texto  text NOT NULL,
    ubicacion    jsonb NOT NULL,
    PRIMARY KEY (consulta_id, indicador, periodo, publicada_en)
);

-- Valor vigente. La clave primaria impide duplicados aunque falle el código.
CREATE TABLE nucleo.observacion (
    indicador      text NOT NULL REFERENCES nucleo.indicador,
    periodo        date NOT NULL,
    fuente         text NOT NULL REFERENCES nucleo.fuente,
    valor          numeric NOT NULL,
    valor_texto    text NOT NULL,
    publicada_en   timestamptz NOT NULL,
    consulta_id    bigint NOT NULL REFERENCES operacion.consulta,
    ubicacion      jsonb NOT NULL,
    cargada_en     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (indicador, periodo, fuente)
);

-- Cada valor distinto que publicó la fuente. Solo se añaden filas.
CREATE TABLE nucleo.version_observacion (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    indicador    text NOT NULL,
    periodo      date NOT NULL,
    fuente       text NOT NULL,
    valor        numeric NOT NULL,
    valor_texto  text NOT NULL,
    publicada_en timestamptz NOT NULL,
    consulta_id  bigint NOT NULL REFERENCES operacion.consulta,
    ubicacion    jsonb NOT NULL,
    cargada_en   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (indicador, periodo, fuente, publicada_en, consulta_id),
    FOREIGN KEY (indicador, periodo, fuente) REFERENCES nucleo.observacion
);

-- El Banco Mundial publica el mismo dato con ruido en los últimos decimales
-- (2.21568764237058 y 2.21568764237062). Eso no es una revisión.
CREATE FUNCTION nucleo.difiere(a numeric, b numeric) RETURNS boolean
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS
$$ SELECT abs(a - b) > 1e-9 * greatest(abs(a), abs(b)) $$;
