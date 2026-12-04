"""Punto de entrada principal de SteticPro (Streamlit)."""

from __future__ import annotations

import streamlit as st

from db.database import DEFAULT_DB_PATH, init_db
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

    with st.sidebar:
        st.title("SteticPro")
        st.caption("Punto Láser Center S.A.S. — Sede Manizales")
        st.caption(f"Fecha hoy (Colombia): {formatear_fecha(hoy_bogota())}")
        st.divider()
        seleccion = st.radio(
            "Navegación",
            options=list(PAGINAS.keys()),
            index=5,  # Abre inicialmente en Configuración en Fase 0
        )
        st.divider()
        st.caption("Versión de desarrollo — Fase 0")

    PAGINAS[seleccion]()


if __name__ == "__main__":
    main()
