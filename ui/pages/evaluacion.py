"""Vista de Evaluación de jornadas cerradas y análisis de desempeño (Fase 5)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from db.services.evaluacion import (
    EvaluacionError,
    listar_jornadas_evaluadas,
    obtener_detalle_evaluacion,
    obtener_serie_historica_evaluaciones,
)
from ui.components.banner_completitud import render_banner_bloqueo
from ui.components.charts_evaluacion import (
    construir_grafico_cabinas_evaluacion,
    construir_grafico_composicion_z,
    construir_grafico_desviaciones_citas,
    construir_grafico_evolucion_z,
)


def _ir_a_ejecucion() -> None:
    st.session_state["pagina_actual"] = "Ejecución del día"


def render() -> None:
    st.title("Evaluación de la jornada")
    if not render_banner_bloqueo("evaluar"):
        return

    listado = listar_jornadas_evaluadas()
    evaluadas = listado["evaluadas"]
    pendientes = listado["pendientes"]

    if not evaluadas:
        st.info(
            "Aún no hay jornadas cerradas y evaluadas. Para calcular $Z_1$, $Z_2$, $Z_3$ y $Z$, "
            "registra los tiempos reales y cierra la jornada en **Ejecución del día**."
        )
        if pendientes:
            st.markdown("**Jornadas con citas pendientes de cierre:**")
            for p in pendientes[:5]:
                st.write(
                    f"- **{p['fecha_col']}** — Estado: `{p['estado']}` · "
                    f"{p['citas_confirmadas']} cita(s) confirmada(s)"
                )
        st.button(
            "Ir a Ejecución del día",
            type="primary",
            on_click=_ir_a_ejecucion,
            key="eval_btn_ir_ejecucion_vacio",
        )
        return

    # Selector de jornada evaluada
    opciones_fecha = [e["fecha"] for e in evaluadas]
    etiquetas_por_fecha = {
        e["fecha"]: (
            f"{e['fecha_col']} · Z = {e['z_total']:.2f} "
            f"(Z₁={e['z1']:.1f}, Z₂={e['z2']:.1f}, Z₃={e['z3']:.1f}) · "
            f"{e['citas_confirmadas']} citas"
        )
        for e in evaluadas
    }

    col_sel, col_nav = st.columns([4.5, 1.5])
    with col_sel:
        fecha_sel = st.selectbox(
            "Seleccionar jornada evaluada",
            options=opciones_fecha,
            format_func=lambda f: etiquetas_por_fecha[f],
            key="eval_fecha_seleccionada",
        )
    with col_nav:
        st.markdown("<div style='height: 28px'></div>", unsafe_allow_html=True)
        st.button(
            "Ir a Ejecución del día",
            use_container_width=True,
            on_click=_ir_a_ejecucion,
            key="eval_btn_ir_ejecucion",
        )

    try:
        detalle = obtener_detalle_evaluacion(fecha_sel)
    except EvaluacionError as exc:
        st.error(str(exc))
        return

    historica = obtener_serie_historica_evaluaciones()
    ev = detalle["evaluacion"]
    desc = detalle["descomposicion"]
    snap = detalle["snapshot"]
    op = detalle["resumen_operativo"]
    comp_pesos = detalle["comparativo_pesos_actuales"]

    # KPIs principales de la jornada evaluada
    k1, k2, k3, k4, k5, k6 = st.columns(6)
    k1.metric(
        "Z₁ · Espera prom.",
        f"{ev['z1']:.2f} min",
        help=f"Aporte ponderado: {desc['aporte_z1']:.2f} ({desc['pct_z1']:.1f}% de Z)",
    )
    k2.metric(
        "Z₂ · Extra prom.",
        f"{ev['z2']:.2f} min",
        help=f"Aporte ponderado: {desc['aporte_z2']:.2f} ({desc['pct_z2']:.1f}% de Z)",
    )
    k3.metric(
        "Z₃ · Inactivo prom.",
        f"{ev['z3']:.2f} min",
        help=f"Aporte ponderado: {desc['aporte_z3']:.2f} ({desc['pct_z3']:.1f}% de Z)",
    )
    k4.metric(
        "Z · Función objetivo",
        f"{ev['z_total']:.2f}",
        help=f"Z = {ev['w1_usado']:g}·Z₁ + {ev['w2_usado']:g}·Z₂ + {ev['w3_usado']:g}·Z₃",
    )
    k5.metric(
        "Asistencia",
        f"{op['tasa_asistencia_pct']:.0f}%",
        help=f"{op['citas_atendidas']} atendida(s) de {op['total_citas_confirmadas']} confirmada(s)",
    )
    k6.metric(
        "Puntualidad (≤ τ)",
        f"{op['tasa_puntualidad_pct']:.0f}%",
        help=f"Tolerancia congelada τ = {snap['tau']:g} min",
    )

    # Ficha de auditoría del snapshot congelado y sensibilidad frente a pesos actuales
    with st.expander(
        f"Auditoría del snapshot congelado (Configuración v{snap['version']} · Cerrada: {ev['calculado_en']})",
        expanded=False,
    ):
        s1, s2, s3, s4 = st.columns(4)
        s1.write(f"**Jornada:** {snap['apertura']} – {snap['cierre']} ($T = {snap['duracion_T']}$ min)")
        s2.write(
            f"**Buffers |B|:** {snap['minutos_buffer_B']} min · "
            f"**Disp./cabina:** {snap['tiempo_disponible_cabina']} min"
        )
        s3.write(
            f"**Bloques:** $k = {snap['k']:g}$, $\delta = {snap['delta']:g}$ min, "
            f"$\tau = {snap['tau']:g}$ min, $g = {snap['grilla_g']}$ min"
        )
        s4.write(
            f"**Pesos usados:** $w_1 = {ev['w1_usado']:g}$, "
            f"$w_2 = {ev['w2_usado']:g}$, $w_3 = {ev['w3_usado']:g}$"
        )

        if comp_pesos and comp_pesos["difieren"]:
            st.info(
                f"Los pesos de la configuración activa actual (v{comp_pesos['version_activa']}: "
                f"w₁={comp_pesos['w1_actual']:g}, w₂={comp_pesos['w2_actual']:g}, w₃={comp_pesos['w3_actual']:g}) "
                f"difieren del snapshot con el que se cerró esta jornada. Con los pesos actuales esta "
                f"misma ejecución obtendría **Z = {comp_pesos['z_con_pesos_actuales']:.2f}** "
                f"({comp_pesos['diferencia_z']:+.2f} respecto al Z histórico congelado)."
            )

    if ev["advertencias"]:
        with st.expander(f"Advertencias registradas al cierre ({len(ev['advertencias'])})", expanded=True):
            for adv in ev["advertencias"]:
                st.warning(adv)

    # Fila 1 de gráficos: Descomposición de Z + Balance por cabina
    g1, g2 = st.columns(2)
    with g1:
        fig_z = construir_grafico_composicion_z(detalle, historica["promedios"])
        st.plotly_chart(fig_z, use_container_width=True)
    with g2:
        fig_cab = construir_grafico_cabinas_evaluacion(detalle["detalle_cabinas"])
        st.plotly_chart(fig_cab, use_container_width=True)

    # Fila 2 de gráficos: Desviaciones por cita vs τ + Evolución histórica (si hay >= 2 jornadas)
    fig_desv = construir_grafico_desviaciones_citas(detalle["citas"], tau=float(snap["tau"]))
    st.plotly_chart(fig_desv, use_container_width=True)

    if len(historica["serie"]) >= 2:
        fig_evol = construir_grafico_evolucion_z(historica["serie"])
        st.plotly_chart(fig_evol, use_container_width=True)

    # Tablas analíticas detalladas
    st.subheader("Desglose operativo por cabina")
    df_cab = pd.DataFrame(
        [
            {
                "Cabina": d["cabina_nombre"],
                "Colaboradora": d["colaboradora"],
                "Citas atendidas": d["citas_atendidas"],
                "Ocupación efectiva U_c (min)": round(d["ocupacion_efectiva"], 1),
                "Tiempo disponible (min)": round(d["tiempo_disponible"], 1),
                "Utilización (%)": round(d["utilizacion_pct"], 1),
                "Tiempo inactivo (min)": round(d["tiempo_inactivo"], 1),
                "Tiempo extra > T (min)": round(d["tiempo_extra"], 1),
            }
            for d in detalle["detalle_cabinas"]
        ]
    )
    st.dataframe(df_cab, use_container_width=True, hide_index=True)

    st.subheader("Desempeño según origen de agendamiento")
    df_orig = pd.DataFrame(
        [
            {
                "Origen de decisión": r["origen_etiqueta"],
                "Citas confirmadas": r["total_citas"],
                "Atendidas": r["atendidas"],
                "No atendidas": r["no_atendidas"],
                "Espera promedio (min)": (
                    round(r["espera_promedio_min"], 2)
                    if r["espera_promedio_min"] is not None
                    else "—"
                ),
                "Desv. llegada prom. (min)": (
                    f"{r['desv_llegada_prom_min']:+.1f}"
                    if r["desv_llegada_prom_min"] is not None
                    else "—"
                ),
                "Desv. duración prom. (min)": (
                    f"{r['desv_duracion_prom_min']:+.1f}"
                    if r["desv_duracion_prom_min"] is not None
                    else "—"
                ),
            }
            for r in detalle["resumen_origen"]
        ]
    )
    st.dataframe(df_orig, use_container_width=True, hide_index=True)

    st.subheader("Auditoría cita por cita: Planeado vs. Real ejecutado")
    df_citas = pd.DataFrame(
        [
            {
                "Cabina": c["cabina_nombre"],
                "Cliente": c["cliente_nombre"],
                "Procedimiento": c["procedimiento_nombre"],
                "Origen": c["origen_etiqueta"],
                "Plan [s_n, s_n+Δ)": f"{c['hora_planeada_inicio']} – {c['hora_planeada_fin']}",
                "Llegada a_n": c["llegada_real_hhmm"] or "—",
                "Desv. llegada (min)": (
                    f"{c['retraso_llegada_min']:+.0f}"
                    if c["retraso_llegada_min"] is not None
                    else "—"
                ),
                "Real [I_n, F_n)": (
                    f"{c['inicio_real_hhmm']} – {c['fin_real_hhmm']}"
                    if c["inicio_real_hhmm"] and c["fin_real_hhmm"]
                    else "—"
                ),
                "Espera (min)": round(c["espera_min"], 1) if c["espera_min"] is not None else "—",
                "Δ reservado vs. real (min)": (
                    f"{c['delta_reservado']} vs {c['duracion_real_min']:.0f}"
                    if c["duracion_real_min"] is not None
                    else f"{c['delta_reservado']} vs —"
                ),
                "Estado final": c["estado_final_etiqueta"],
            }
            for c in detalle["citas"]
        ]
    )
    st.dataframe(df_citas, use_container_width=True, hide_index=True)
