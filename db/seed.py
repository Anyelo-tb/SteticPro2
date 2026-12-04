"""Carga inicial idempotente de datos provenientes del informe (Sección 5.2).

Solo se precargan:
- 3 cabinas (sin colaboradora asignada).
- Registro inicial de `parametros_config` versión 1 completamente en NULL.
- 9 procedimientos de la Tabla 1 con `nombre`, `categoria`, `mu` y `requiere_maquina`
  (`sigma` y `rho` nacen en NULL).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

BOGOTA_TZ = ZoneInfo("America/Bogota")

CABINAS_INICIALES: tuple[tuple[int, str], ...] = (
    (1, "Cabina 1"),
    (2, "Cabina 2"),
    (3, "Cabina 3"),
)

# Tabla 1 del informe (Sección 5.2 de SPEC.md):
# (categoria, nombre, mu_min, requiere_maquina)
PROCEDIMIENTOS_INICIALES: tuple[tuple[str, str, float, int], ...] = (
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


def _ahora_bogota_iso() -> str:
    return datetime.now(BOGOTA_TZ).isoformat(timespec="seconds")


def seed_initial_data(conn: sqlite3.Connection) -> None:
    """Inserta los datos base únicamente si aún no existen en la base de datos."""
    ahora = _ahora_bogota_iso()

    # 1. Tres cabinas físicas (colaboradora en NULL)
    for cabina_id, nombre in CABINAS_INICIALES:
        conn.execute(
            """
            INSERT OR IGNORE INTO cabinas (id, nombre, colaboradora)
            VALUES (?, ?, NULL)
            """,
            (cabina_id, nombre),
        )

    # 2. Versión inicial de parámetros completamente vacía (NULL)
    existe_config = conn.execute(
        "SELECT COUNT(*) AS total FROM parametros_config"
    ).fetchone()["total"]
    if existe_config == 0:
        conn.execute(
            """
            INSERT INTO parametros_config (
                version, creado_en,
                apertura, cierre, k, delta, tau, grilla_g, w1, w2, w3,
                sim_n_replicas, sim_seed,
                sim_distribucion_duracion, sim_distribucion_desfase,
                umbral_muy_favorable, umbral_favorable, umbral_similar
            ) VALUES (
                1, ?,
                NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
                NULL, NULL,
                NULL, NULL,
                NULL, NULL, NULL
            )
            """,
            (ahora,),
        )

    # 3. Procedimientos de la Tabla 1 solo si la tabla está vacía
    existe_procs = conn.execute(
        "SELECT COUNT(*) AS total FROM procedimientos"
    ).fetchone()["total"]
    if existe_procs == 0:
        for categoria, nombre, mu, requiere_maquina in PROCEDIMIENTOS_INICIALES:
            conn.execute(
                """
                INSERT INTO procedimientos (
                    nombre, categoria, mu, sigma, rho,
                    requiere_maquina, activo, creado_en, actualizado_en
                ) VALUES (?, ?, ?, NULL, NULL, ?, 1, ?, ?)
                """,
                (nombre, categoria, mu, requiere_maquina, ahora, ahora),
            )
