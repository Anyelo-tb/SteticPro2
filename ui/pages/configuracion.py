"""Vista inicial (Fase 0) para Configuración.

En la Fase 1 se habilitarán los formularios editables y el panel de completitud.
En la Fase 0 se muestran los datos precargados en modo solo lectura para verificación.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from db.database import DEFAULT_DB_PATH, get_connection


def render() -> None:
    st.header("Configuración")
    st.info(
        "Fase 0 completada: la base de datos está inicializada con los 9 procedimientos "
        "de la Tabla 1 del informe y todos los parámetros del modelo en blanco (`NULL`). "
        "En la **Fase 1** se habilitará la edición completa y el bloqueo por completitud."
    )

    with get_connection(DEFAULT_DB_PATH) as conn:
        procs = conn.execute(
            """
            SELECT categoria AS "Categoría",
                   nombre AS "Procedimiento",
                   mu AS "μ (min)",
                   sigma AS "σ (min)",
                   rho AS "ρ (min)",
                   CASE WHEN requiere_maquina = 1 THEN 'Sí' ELSE 'No' END AS "Usa máquina láser"
            FROM procedimientos
            ORDER BY id
            """
        ).fetchall()
        cabinas = conn.execute(
            """
            SELECT id AS "ID",
                   nombre AS "Cabina",
                   COALESCE(colaboradora, 'Sin definir') AS "Colaboradora"
            FROM cabinas
            ORDER BY id
            """
        ).fetchall()

    st.subheader("Procedimientos precargados (Tabla 1 del informe)")
    df_procs = pd.DataFrame([dict(row) for row in procs])
    st.dataframe(df_procs, use_container_width=True, hide_index=True)

    st.subheader("Cabinas")
    df_cabinas = pd.DataFrame([dict(row) for row in cabinas])
    st.dataframe(df_cabinas, use_container_width=True, hide_index=True)
