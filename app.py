"""Punto de entrada principal de SteticPro (Streamlit)."""

from __future__ import annotations

import streamlit as st

from db.database import DEFAULT_DB_PATH, get_connection, init_db
from db.services.configuracion import evaluar_completitud
from ui.pages import (
    agenda,
    configuracion,
    ejecucion,
    evaluacion,
    historial,
    simulacion,
)
from ui.utils import formatear_fecha, hoy_bogota

PAGINAS = {
    "Agenda": agenda.render,
    "Ejecución del día": ejecucion.render,
    "Evaluación": evaluacion.render,
    "Simulación": simulacion.render,
    "Historial": historial.render,
    "Configuración": configuracion.render,
}


def main() -> None:
    st.set_page_config(
        page_title="SteticPro — Punto Láser Center",
        page_icon="📅",
        layout="wide",
    )

    # Inicialización idempotente de la base de datos SQLite
    init_db(DEFAULT_DB_PATH)

    if "pagina_actual" not in st.session_state:
        st.session_state["pagina_actual"] = "Configuración"

    with get_connection(DEFAULT_DB_PATH) as conn:
        estado = evaluar_completitud(conn)

    with st.sidebar:
        st.title("SteticPro")
        st.caption("Punto Láser Center S.A.S. — Sede Manizales")
        st.caption(f"Fecha hoy (Colombia): {formatear_fecha(hoy_bogota())}")
        st.divider()

        opciones = list(PAGINAS.keys())
        seleccion = st.radio(
            "Navegación",
            options=opciones,
            key="pagina_actual",
        )
        st.divider()

        if estado["puede_agendar"] and estado["puede_evaluar"]:
            st.success("Configuración completa")
        elif estado["puede_agendar"]:
            st.warning("Faltan parámetros para evaluar Z")
        else:
            st.error("Configuración pendiente")

        st.caption("Versión de desarrollo — Fase 1")

    PAGINAS[seleccion]()


if __name__ == "__main__":
    main()
