"""Vista inicial (Fase 0) para Agenda."""

import streamlit as st


def render() -> None:
    st.header("Agenda")
    st.info(
        "Módulo planificado para **Fase 3**. Programación asistida con heurística constructiva (Best-Fit y Least-Loaded), línea de tiempo de 3 cabinas + máquina láser y explicación de cada recomendación."
    )
