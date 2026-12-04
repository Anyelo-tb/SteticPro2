"""Vista inicial (Fase 0) para Historial y exportación."""

import streamlit as st


def render() -> None:
    st.header("Historial y exportación")
    st.info(
        "Módulo planificado para **Fase 7**. Consulta de jornadas cerradas, evolución de indicadores, exportación a Excel/CSV y respaldo de la base de datos."
    )
