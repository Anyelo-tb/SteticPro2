"""Carga inicial idempotente basada estrictamente en la Tabla 1 de SPEC.md.

Regla fundamental:
- Solo se precargan los 9 procedimientos con nombre, categoría, mu y requiere_maquina.
- sigma y rho nacen en NULL.
- Las 3 cabinas nacen sin nombre de colaboradora asignado (NULL).
- El registro inicial de ParametrosConfig nace con todos los parámetros del modelo en NULL.
"""

from __future__ import annotations

import sqlite3

from db.database import now_bogota_iso

# Tabla 1 del informe (SPEC.md sección 5.2): (categoria, nombre, mu, requiere_maquina)
PROCEDIMIENTOS_TABLA_1: tuple[tuple[str, str, float, int], ...] = (
    ("Depilación láser", "Zona Mini", 5.0, 1),
    ("Depilación láser", "Zonas pequeñas", 10.0, 1),
    ("Depilación láser", "Zonas medianas", 20.0, 1),
    ("Depilación láser", "Zonas grandes", 60.0, 1),
    ("Tratamientos faciales", "Limpieza facial, Hydrafacial", 45.0, 0),
    ("Tratamientos faciales", "Plasma, Tensaglow", 60.0, 0),
    ("Masajes", "Relajante localizado y espalda completa", 40.0, 0),
    ("Masajes", "Relajante cuerpo entero", 60.0, 0),
    ("Tratamientos corporales", "Tensalipo, Curvylipo, Celuglow, Tensamax", 60.0, 0),
)

CABINAS_INICIALES: tuple[tuple[int, str], ...] = (
    (1, "Cabina 1"),
    (2, "Cabina 2"),
    (3, "Cabina 3"),
)


def seed_initial_data(conn: sqlite3.Connection) -> None:
    """Inserta los datos base si aún no existen, sin inventar parámetros del modelo."""
    # 1. Cabinas (1, 2, 3) con colaboradora en NULL
    for cabina_id, nombre in CABINAS_INICIALES:
        conn.execute(
            """
            INSERT OR IGNORE INTO cabina (id, nombre, colaboradora)
            VALUES (?, ?, NULL)
            """,
            (cabina_id, nombre),
        )

    # 2. Configuración inicial completamente vacía (solo si no hay ninguna versión creada)
    existe_config = conn.execute(
        "SELECT COUNT(*) FROM parametros_config"
    ).fetchone()[0]
    if existe_config == 0:
        conn.execute(
            """
            INSERT INTO parametros_config (
                version, activo,
                apertura, cierre, k, delta, tau, grilla_g,
                w1, w2, w3,
                n_replicas, seed,
                umbral_muy_favorable, umbral_favorable, umbral_similar,
                creado_en
            ) VALUES (
                1, 1,
                NULL, NULL, NULL, NULL, NULL, NULL,
                NULL, NULL, NULL,
                NULL, NULL,
                NULL, NULL, NULL,
                ?
            )
            """,
            (now_bogota_iso(),),
        )

    # 3. Procedimientos de Tabla 1 (solo si la tabla está vacía para respetar ediciones futuras)
    existen_procs = conn.execute(
        "SELECT COUNT(*) FROM procedimiento"
    ).fetchone()[0]
    if existen_procs == 0:
        for categoria, nombre, mu, requiere_maquina in PROCEDIMIENTOS_TABLA_1:
            conn.execute(
                """
                INSERT INTO procedimiento (
                    nombre, categoria, mu, sigma, rho, requiere_maquina, activo
                ) VALUES (?, ?, ?, NULL, NULL, ?, 1)
                """,
                (nombre, categoria, mu, requiere_maquina),
            )
