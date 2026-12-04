"""Esquema SQLite de SteticPro (Sección 5.1 de SPEC.md).

Todos los parámetros del modelo matemático nacen en NULL (sin valores inventados).
"""

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS parametros_config (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version INTEGER NOT NULL UNIQUE,
    creado_en TEXT NOT NULL,
    apertura TEXT NULL,
    cierre TEXT NULL,
    k REAL NULL,
    delta REAL NULL,
    tau REAL NULL,
    grilla_g INTEGER NULL,
    w1 REAL NULL,
    w2 REAL NULL,
    w3 REAL NULL,
    sim_n_replicas INTEGER NULL,
    sim_seed INTEGER NULL,
    sim_distribucion_duracion TEXT NULL,
    sim_distribucion_desfase TEXT NULL,
    umbral_muy_favorable REAL NULL,
    umbral_favorable REAL NULL,
    umbral_similar REAL NULL
);

CREATE TABLE IF NOT EXISTS bloques_buffer (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parametros_id INTEGER NOT NULL,
    hora_inicio TEXT NOT NULL,
    hora_fin TEXT NOT NULL,
    etiqueta TEXT NOT NULL,
    FOREIGN KEY (parametros_id) REFERENCES parametros_config(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS procedimientos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL UNIQUE,
    categoria TEXT NOT NULL,
    mu REAL NOT NULL CHECK (mu > 0),
    sigma REAL NULL CHECK (sigma IS NULL OR sigma >= 0),
    rho REAL NULL CHECK (rho IS NULL OR rho >= 0),
    requiere_maquina INTEGER NOT NULL CHECK (requiere_maquina IN (0, 1)),
    activo INTEGER NOT NULL DEFAULT 1 CHECK (activo IN (0, 1)),
    creado_en TEXT NOT NULL,
    actualizado_en TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cabinas (
    id INTEGER PRIMARY KEY CHECK (id IN (1, 2, 3)),
    nombre TEXT NOT NULL UNIQUE,
    colaboradora TEXT NULL
);

CREATE TABLE IF NOT EXISTS clientes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    telefono TEXT NULL,
    creado_en TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jornadas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha TEXT NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('abierta', 'en_ejecucion', 'cerrada')),
    es_sintetica INTEGER NOT NULL DEFAULT 0 CHECK (es_sintetica IN (0, 1)),
    parametros_snapshot_id INTEGER NOT NULL,
    procedimientos_snapshot_json TEXT NULL,
    creado_en TEXT NOT NULL,
    FOREIGN KEY (parametros_snapshot_id) REFERENCES parametros_config(id)
);

CREATE TABLE IF NOT EXISTS citas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jornada_id INTEGER NOT NULL,
    cliente_id INTEGER NOT NULL,
    procedimiento_id INTEGER NOT NULL,
    s_n INTEGER NOT NULL CHECK (s_n >= 0),
    c_n INTEGER NOT NULL CHECK (c_n IN (1, 2, 3)),
    delta_reservado INTEGER NOT NULL CHECK (delta_reservado > 0),
    ventana_inicio TEXT NULL,
    ventana_fin TEXT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('confirmada', 'cancelada')),
    origen TEXT NOT NULL CHECK (origen IN ('recomendada', 'alternativa', 'manual')),
    registro_decision_json TEXT NULL,
    creado_en TEXT NOT NULL,
    FOREIGN KEY (jornada_id) REFERENCES jornadas(id) ON DELETE CASCADE,
    FOREIGN KEY (cliente_id) REFERENCES clientes(id),
    FOREIGN KEY (procedimiento_id) REFERENCES procedimientos(id),
    FOREIGN KEY (c_n) REFERENCES cabinas(id)
);

CREATE TABLE IF NOT EXISTS ejecuciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cita_id INTEGER NOT NULL UNIQUE,
    llegada_real INTEGER NULL,
    inicio_real INTEGER NULL,
    fin_real INTEGER NULL,
    estado_final TEXT NULL CHECK (
        estado_final IS NULL OR estado_final IN (
            'atendida',
            'no_asistio',
            'cancelada_tolerancia',
            'cancelada_previa'
        )
    ),
    notas TEXT NULL,
    actualizado_en TEXT NOT NULL,
    FOREIGN KEY (cita_id) REFERENCES citas(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS evaluaciones_jornada (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jornada_id INTEGER NOT NULL UNIQUE,
    z1 REAL NOT NULL,
    z2 REAL NOT NULL,
    z3 REAL NOT NULL,
    z_total REAL NOT NULL,
    w1_usado REAL NOT NULL,
    w2_usado REAL NOT NULL,
    w3_usado REAL NOT NULL,
    parametros_snapshot_id INTEGER NOT NULL,
    advertencias_json TEXT NULL,
    calculado_en TEXT NOT NULL,
    FOREIGN KEY (jornada_id) REFERENCES jornadas(id) ON DELETE CASCADE,
    FOREIGN KEY (parametros_snapshot_id) REFERENCES parametros_config(id)
);

CREATE TABLE IF NOT EXISTS corridas_simulacion (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jornada_id INTEGER NOT NULL,
    seed INTEGER NOT NULL,
    n_replicas INTEGER NOT NULL CHECK (n_replicas > 0),
    estrategias_json TEXT NOT NULL,
    resultados_resumen_json TEXT NOT NULL,
    ejecutado_en TEXT NOT NULL,
    FOREIGN KEY (jornada_id) REFERENCES jornadas(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_bloques_buffer_parametros
    ON bloques_buffer (parametros_id);
CREATE INDEX IF NOT EXISTS idx_jornadas_fecha
    ON jornadas (fecha, es_sintetica);
CREATE INDEX IF NOT EXISTS idx_citas_jornada
    ON citas (jornada_id, estado);
"""
