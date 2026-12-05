"""Banner bloqueante reutilizable cuando faltan parámetros del modelo (Sección 8.5)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import streamlit as st

from db.database import DEFAULT_DB_PATH
from db.services.configuracion import evaluar_completitud


def ir_a_configuracion() -> None:
    """Redirige la navegación lateral a la pantalla de Configuración."""
    st.session_state["pagina_actual"] = "Configuración"


def render_banner_bloqueo(
    contexto: Literal["agendar", "evaluar"],
    *,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> bool:
    """Muestra un aviso bloqueante si faltan parámetros requeridos.

    Devuelve True si el módulo puede operar, o False si debe permanecer bloqueado.
    """
    estado = evaluar_completitud(db_path)

    if contexto == "agendar":
        if estado.listo_para_agendar:
            if estado.procedimientos_incompletos:
                nombres = ", ".join(
                    f"{p['nombre']} (falta {' y '.join(p['faltantes'])})"
                    for p in estado.procedimientos_incompletos
                )
                st.warning(
                    "Algunos procedimientos activos aún tienen parámetros sin definir "
                    f"y no podrán agendarse hasta completarlos: {nombres}."
                )
            return True

        st.error(
            "**Agendamiento bloqueado — Faltan parámetros del modelo por definir.**\n\n"
            + "\n".join(f"- {m}" for m in estado.mensajes_bloqueo_agendar)
        )
        st.button(
            "Ir a Configuración para completar parámetros",
            type="primary",
            on_click=ir_a_configuracion,
            key=f"btn_ir_config_{contexto}",
        )
        return False

    # contexto == "evaluar"
    if estado.listo_para_evaluar:
        return True

    st.error(
        "**Evaluación bloqueada — Faltan parámetros del modelo por definir.**\n\n"
        + "\n".join(f"- {m}" for m in estado.mensajes_bloqueo_evaluar)
    )
    st.button(
        "Ir a Configuración para completar parámetros",
        type="primary",
        on_click=ir_a_configuracion,
        key=f"btn_ir_config_{contexto}",
    )
    return False
