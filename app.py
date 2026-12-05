"""Punto de entrada principal de SteticPro (Streamlit)."""

from datetime import datetime
import streamlit as st

from db.database import TZ_BOGOTA, init_db
from ui.pages import agenda, configuracion, ejecucion, evaluacion, historial, simulacion

st.set_page_config(
    page_title="SteticPro — Punto Láser Center",
    page_icon="📅",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Inicialización idempotente de la base de datos SQLite
init_db()

PAGINAS = {
    "Configuración": configuracion.render,
    "Agenda": agenda.render,
    "Ejecución del día": ejecucion.render,
    "Evaluación": evaluacion.render,
    "Simulación": simulacion.render,
    "Historial": historial.render,
}

if "pagina_actual" not in st.session_state:
    st.session_state["pagina_actual"] = "Configuración"

with st.sidebar:
    st.title("SteticPro")
    st.caption("Punto Láser Center S.A.S. — Sede Manizales")
    ahora = datetime.now(TZ_BOGOTA)
    st.caption(f"Fecha y hora (CO): {ahora.strftime('%d/%m/%Y %H:%M')}")
    st.divider()
    seleccion = st.radio(
        "Navegación",
        options=list(PAGINAS.keys()),
        key="pagina_actual",
    )
    st.divider()
    st.caption("Fase 6 — Simulación Monte Carlo")

PAGINAS[seleccion]()
