"""Vista de Agenda (bloqueo por completitud activo desde Fase 1; motor en Fase 2 y UI completa en Fase 3)."""

from __future__ import annotations

import streamlit as st

from ui.components.banner_completitud import mostrar_banner_bloqueo


def render() -> None:
    st.header("Agenda")
    if not mostrar_banner_bloqueo("agendar"):
        return

    st.success(
        "Parámetros mínimos completos: el agendamiento está desbloqueado."
    )
    st.info(
        "Módulo planificado para **Fase 3** (tras construir el motor matemático en **Fase 2**): "
        "línea de tiempo de 3 cabinas + máquina láser, recomendación con Best-Fit y Least-Loaded, "
        "alternativas factibles y explicación de cada decisión."
    )
