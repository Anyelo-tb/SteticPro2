"""Vista inicial (Fase 0) para Evaluación."""

import streamlit as st


def render() -> None:
    st.header("Evaluación")
    st.info(
        "Módulo planificado para **Fase 5**. Cálculo trazable de Z1, Z2, Z3 y Z ponderado sobre jornadas cerradas, con comparativa planeado vs. real."
    )
