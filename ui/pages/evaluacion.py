"""Vista de Evaluación (bloqueo por completitud activo desde Fase 1; cálculo Z en Fase 5)."""

from __future__ import annotations

import streamlit as st

from ui.components.banner_completitud import mostrar_banner_bloqueo


def render() -> None:
    st.header("Evaluación")
    if not mostrar_banner_bloqueo("evaluar"):
        return

    st.success(
        "Todos los parámetros para calcular Z1, Z2, Z3 y Z ponderado están completos."
    )
    st.info(
        "Módulo planificado para **Fase 5**: cálculo trazable de la función objetivo sobre "
        "jornadas cerradas y línea de tiempo comparativa planeado vs. real."
    )
