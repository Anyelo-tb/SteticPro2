"""Vista inicial (Fase 0) para Ejecución del día."""

import streamlit as st


def render() -> None:
    st.header("Ejecución del día")
    st.info(
        "Módulo planificado para **Fase 4**. Registro de llegadas reales, inicios, finalizaciones, inasistencias, cancelaciones por tolerancia τ y cierre de jornada."
    )
