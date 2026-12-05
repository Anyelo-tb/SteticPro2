-- Esquema de base de datos SQLite para SteticPro
-- Todos los parámetros del modelo nacen en NULL hasta que el usuario los configure.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS parametros_config (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version INTEGER NOT NULL DEFAULT 1,
    activo INTEGER NOT NULL DEFAULT 1 CHECK (activo IN (0, 1)),
    apertura TEXT,                 -- Formato HH:mm (24 h)
    cierre TEXT,                   -- Formato HH:mm (24 h)
    k REAL,                        -- Factor de seguridad
    delta REAL,                    -- Margen de higienización de la máquina láser (min)
    tau REAL,                      -- Tolerancia máxima de retraso (min)
    grilla_g INTEGER,              -- Granularidad de grilla de inicio (min)
    w1 REAL,                       -- Peso de espera promedio del cliente (Z1)
    w2 REAL,                       -- Peso de tiempo extra promedio (Z2)
    w3 REAL,                       -- Peso de tiempo inactivo promedio (Z3)
    n_replicas INTEGER,            -- Réplicas de simulación
    seed INTEGER,                  -- Semilla determinista de simulación
    umbral_muy_favorable REAL,     -- Corte de percentil (configurable)
    umbral_favorable REAL,         -- Corte de percentil (configurable)
    umbral_similar REAL,           -- Corte de percentil (configurable)
    creado_en TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bloque_buffer (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parametros_config_id INTEGER NOT NULL
        REFERENCES parametros_config(id) ON DELETE CASCADE,
    hora_inicio TEXT NOT NULL,     -- Formato HH:mm
    hora_fin TEXT NOT NULL,        -- Formato HH:mm
    etiqueta TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS procedimiento (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL UNIQUE,
    categoria TEXT NOT NULL,
    mu REAL NOT NULL CHECK (mu > 0),
    sigma REAL CHECK (sigma IS NULL OR sigma >= 0),
    rho REAL CHECK (rho IS NULL OR rho >= 0),
    requiere_maquina INTEGER NOT NULL CHECK (requiere_maquina IN (0, 1)),
    activo INTEGER NOT NULL DEFAULT 1 CHECK (activo IN (0, 1))
);

CREATE TABLE IF NOT EXISTS cabina (
    id INTEGER PRIMARY KEY CHECK (id IN (1, 2, 3)),
    nombre TEXT NOT NULL,
    colaboradora TEXT
);

CREATE TABLE IF NOT EXISTS cliente (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    telefono TEXT,
    creado_en TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jornada (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha TEXT NOT NULL,           -- Formato ISO YYYY-MM-DD (se muestra DD/MM/AAAA)
    estado TEXT NOT NULL DEFAULT 'abierta'
        CHECK (estado IN ('abierta', 'en_ejecucion', 'cerrada')),
    es_sintetica INTEGER NOT NULL DEFAULT 0 CHECK (es_sintetica IN (0, 1)),
    etiqueta_sintetica TEXT,
    parametros_snapshot_id INTEGER REFERENCES parametros_config(id),
    procedimientos_snapshot_json TEXT,
    creado_en TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_jornada_fecha_real
    ON jornada(fecha)
    WHERE es_sintetica = 0;

CREATE TABLE IF NOT EXISTS cita (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jornada_id INTEGER NOT NULL REFERENCES jornada(id) ON DELETE CASCADE,
    cliente_id INTEGER NOT NULL REFERENCES cliente(id),
    procedimiento_id INTEGER NOT NULL REFERENCES procedimiento(id),
    s_n INTEGER NOT NULL CHECK (s_n >= 0),
    c_n INTEGER NOT NULL REFERENCES cabina(id),
    delta_reservado INTEGER NOT NULL CHECK (delta_reservado > 0),
    delta_exacto REAL NOT NULL CHECK (delta_exacto > 0),
    estado TEXT NOT NULL DEFAULT 'confirmada'
        CHECK (estado IN ('confirmada', 'cancelada')),
    origen TEXT NOT NULL
        CHECK (origen IN ('recomendada', 'alternativa', 'manual')),
    registro_decision_json TEXT NOT NULL,
    creado_en TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ejecucion (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cita_id INTEGER NOT NULL UNIQUE REFERENCES cita(id) ON DELETE CASCADE,
    llegada_real REAL,             -- a_n en minutos desde apertura
    inicio_real REAL,              -- I_n en minutos desde apertura
    fin_real REAL,                 -- fin real en minutos desde apertura (ya incluye delta en láser)
    estado_final TEXT CHECK (
        estado_final IS NULL OR
        estado_final IN ('atendida', 'no_asistio', 'cancelada_tolerancia', 'cancelada_previa')
    ),
    notas TEXT
);

CREATE TABLE IF NOT EXISTS evaluacion_jornada (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jornada_id INTEGER NOT NULL REFERENCES jornada(id) ON DELETE CASCADE,
    z1 REAL NOT NULL,
    z2 REAL NOT NULL,
    z3 REAL NOT NULL,
    z_total REAL NOT NULL,
    w1_usado REAL NOT NULL,
    w2_usado REAL NOT NULL,
    w3_usado REAL NOT NULL,
    parametros_snapshot_id INTEGER NOT NULL REFERENCES parametros_config(id),
    advertencias_json TEXT NOT NULL DEFAULT '[]',
    calculado_en TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS corrida_simulacion (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jornada_id INTEGER NOT NULL REFERENCES jornada(id) ON DELETE CASCADE,
    seed INTEGER NOT NULL,
    n_replicas INTEGER NOT NULL CHECK (n_replicas > 0),
    estrategias_json TEXT NOT NULL,
    resultados_resumen_json TEXT NOT NULL,
    creado_en TEXT NOT NULL
);
