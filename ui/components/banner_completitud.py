"""Banner bloqueante de completitud de parámetros (Sección 8.5 de SPEC.md)."""

from __future__ import annotations

from typing import Literal

import streamlit as st

from db.database import DEFAULT_DB_PATH, get_connection
from db.services.configuracion import evaluar_completitud


def mostrar_banner_bloqueo(modo: Literal["agendar", "evaluar"]) -> bool:
    """Verifica si los parámetros están completos para el módulo indicado.

    Devuelve `True` si el módulo puede operar, o muestra un banner bloqueante
    con acceso directo a Configuración y devuelve `False`.
    """
    with get_connection(DEFAULT_DB_PATH) as conn:
        estado = evaluar_completitud(conn)

    habilitado = (
        estado["puede_agendar"] if modo == "agendar" else estado["puede_evaluar"]
    )
    faltantes = (
        estado["faltantes_agendar"]
        if modo == "agendar"
        else estado["faltantes_evaluar"]
    )

    if not habilitado:
        accion = "agendar citas" if modo == "agendar" else "evaluar la función objetivo Z"
        lineas = [
            f"**Configuración incompleta:** no es posible {accion} hasta definir los siguientes parámetros obligatorios:",
            "",
        ]
        for item in faltantes:
            lineas.append(f"- **{item['seccion']}** → {item['descripcion']}")
        st.error("\n".join(lineas))

        if st.button(
            "Ir a Configuración para completarlos",
            key=f"btn_ir_config_{modo}",
            type="primary",
        ):
            st.session_state["pagina_actual"] = "Configuración"
            st.rerun()
        return False

    if modo == "agendar" and estado["procedimientos_incompletos"]:
        nombres = ", ".join(
            f"{p['nombre']} (falta {' y '.join(p['faltantes'])})"
            for p in estado["procedimientos_incompletos"]
        )
        st.warning(
            f"Hay {len(estado['procedimientos_incompletos'])} procedimiento(s) activo(s) "
            f"sin σ o ρ definidos; permanecerán deshabilitados al agendar hasta completarlos: {nombres}."
        )

    return True
