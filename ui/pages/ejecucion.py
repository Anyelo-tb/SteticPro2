"""Vista de Ejecución del día y cierre de jornada (Fase 4)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd
import streamlit as st

from db.database import TZ_BOGOTA
from db.services.agenda import formatear_fecha_col, minutos_a_hhmm
from db.services.ejecucion import (
    ETIQUETAS_ESTADO_FINAL,
    EjecucionError,
    cerrar_jornada,
    guardar_ejecucion_cita,
    obtener_panel_ejecucion,
    precargar_ejecucion_segun_plan,
    previsualizar_cierre_jornada,
)
from engine.metrics import ESTADOS_FINALES_VALIDOS
from ui.components.gantt_ejecucion import construir_gantt_ejecucion


ESTADO_JORNADA_BADGE = {
    "abierta": "🟢 Abierta",
    "en_ejecucion": "🟡 En ejecución",
    "cerrada": "🔒 Cerrada",
}


def _hoy_bogota() -> date:
    return datetime.now(TZ_BOGOTA).date()


def _cambiar_fecha_ejecucion(nueva_fecha: date) -> None:
    st.session_state["ejecucion_fecha_sel"] = nueva_fecha


def _opciones_hora_ejecucion(apertura: str, duracion_T: int) -> list[str]:
    """Genera horas HH:mm desde apertura hasta cierre + 3 h (para registrar tiempo extra)."""
    max_min = min(duracion_T + 180, 23 * 60 + 55)
    horas: list[str] = []
    t = 0
    while t <= max_min:
        try:
            horas.append(minutos_a_hhmm(t, apertura))
        except Exception:
            break
        t += 5
    return horas


def render() -> None:
    st.title("Ejecución del día y cierre de jornada")

    if "ejecucion_fecha_sel" not in st.session_state:
        st.session_state["ejecucion_fecha_sel"] = _hoy_bogota()

    fecha_sel: date = st.session_state["ejecucion_fecha_sel"]
    panel = obtener_panel_ejecucion(fecha_sel.isoformat())
    estado_jornada = panel["estado_jornada"]
    params = panel["parametros"]
    resumen = panel["resumen"]

    # Barra superior de navegación por fecha
    col_prev, col_date, col_hoy, col_next, col_badge = st.columns([1.2, 2.0, 1.0, 1.2, 2.6])
    with col_prev:
        st.button(
            "◀ Anterior",
            use_container_width=True,
            on_click=_cambiar_fecha_ejecucion,
            args=(fecha_sel - timedelta(days=1),),
            key="ej_btn_prev",
        )
    with col_date:
        nueva_f = st.date_input(
            "Fecha de ejecución",
            value=fecha_sel,
            format="DD/MM/YYYY",
            label_visibility="collapsed",
            key="ej_date_input",
        )
        if nueva_f != fecha_sel:
            st.session_state["ejecucion_fecha_sel"] = nueva_f
            st.rerun()
    with col_hoy:
        st.button(
            "Hoy",
            use_container_width=True,
            on_click=_cambiar_fecha_ejecucion,
            args=(_hoy_bogota(),),
            key="ej_btn_hoy",
        )
    with col_next:
        st.button(
            "Siguiente ▶",
            use_container_width=True,
            on_click=_cambiar_fecha_ejecucion,
            args=(fecha_sel + timedelta(days=1),),
            key="ej_btn_next",
        )
    with col_badge:
        badge = ESTADO_JORNADA_BADGE.get(estado_jornada, estado_jornada)
        tau_txt = f"τ = {params['tau']:g} min" if params.get("tau") is not None else "τ sin definir"
        st.markdown(
            f"**{formatear_fecha_col(fecha_sel.isoformat())}** · {badge} · `{tau_txt}`"
        )

    citas: list[dict[str, Any]] = panel["citas"]
    if not citas:
        st.info(
            f"No existen citas confirmadas para el **{formatear_fecha_col(fecha_sel.isoformat())}**. "
            "Agenda citas primero en la sección **Agenda**."
        )
        return

    # KPIs operativos del día
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Citas confirmadas", resumen["total_confirmadas"])
    k2.metric(
        "Registradas / Pendientes",
        f"{resumen['registradas']} / {resumen['pendientes_registro']}",
    )
    k3.metric("Atendidas", resumen["atendidas"])
    k4.metric(
        "No asistió / Canceladas",
        resumen["no_asistio"]
        + resumen["cancelada_tolerancia"]
        + resumen["cancelada_previa"],
    )

    # Diagrama Gantt comparativo Planeado vs. Real
    fig = construir_gantt_ejecucion(
        citas=citas,
        buffers=panel["buffers"],
        cabinas=panel["cabinas"],
        apertura_str=params["apertura"],
        duracion_T=panel["duracion_T"],
        fecha_col=panel["fecha_col"],
    )
    st.plotly_chart(fig, use_container_width=True)

    es_cerrada = estado_jornada == "cerrada"

    # Acción rápida de precarga cuando aún no está cerrada
    if not es_cerrada and resumen["pendientes_registro"] > 0:
        col_prec, col_hint = st.columns([2.2, 4.8])
        with col_prec:
            if st.button(
                "⚡ Precargar citas pendientes según horario planeado",
                use_container_width=True,
                key="btn_precargar_plan",
            ):
                try:
                    n_act = precargar_ejecucion_segun_plan(
                        fecha_sel.isoformat(), solo_pendientes=True
                    )
                    st.success(f"Se precargaron {n_act} cita(s) con sus horarios planeados.")
                    st.rerun()
                except EjecucionError as exc:
                    st.error(str(exc))
        with col_hint:
            st.caption(
                "Completa automáticamente a_n = s_n, I_n = s_n y F_n = s_n + Δ en las citas pendientes; "
                "luego puedes ajustar individualmente las que tuvieron retrasos o variaciones."
            )

    st.subheader("Registro de tiempos reales por cita")
    st.caption(
        "Registra la hora real de llegada (**a_n**), inicio de atención (**I_n**) y finalización (**F_n**, "
        "incluyendo el margen de higienización δ en procedimientos con máquina láser)."
    )

    for cita in citas:
        cid = cita["id"]
        estado_actual = cita["estado_final"]
        etiqueta_estado = ETIQUETAS_ESTADO_FINAL.get(estado_actual, "⏳ Pendiente")
        prefijo_laser = "⚡ " if cita["requiere_maquina"] else ""
        alerta_tau = " · ⚠️ Retraso > τ" if cita["excede_tolerancia"] else ""

        titulo_exp = (
            f"{cita['hora_planeada_inicio']}–{cita['hora_planeada_fin']} · "
            f"{cita['cabina_nombre']} · {prefijo_laser}{cita['procedimiento_nombre']} "
            f"({cita['cliente_nombre']}) — [{etiqueta_estado}{alerta_tau}]"
        )

        with st.expander(titulo_exp, expanded=(estado_actual is None and not es_cerrada)):
            if cita["excede_tolerancia"]:
                st.warning(
                    f"La llegada real ({cita['llegada_real_hhmm']}) supera la tolerancia "
                    f"τ = {params['tau']:g} min respecto al inicio planeado "
                    f"({cita['hora_planeada_inicio']}, retraso de {cita['retraso_llegada_min']:.0f} min)."
                )

            with st.form(key=f"form_ejecucion_cita_{cid}"):
                c_est, c_a, c_i, c_f = st.columns([2.2, 1.3, 1.3, 1.3])
                idx_est = (
                    ESTADOS_FINALES_VALIDOS.index(estado_actual)
                    if estado_actual in ESTADOS_FINALES_VALIDOS
                    else 0
                )
                nuevo_estado = c_est.selectbox(
                    "Estado final de la cita",
                    options=list(ESTADOS_FINALES_VALIDOS),
                    index=idx_est,
                    format_func=lambda x: ETIQUETAS_ESTADO_FINAL[x],
                    disabled=es_cerrada,
                    key=f"sel_est_{cid}",
                )
                llegada_val = c_a.text_input(
                    "Llegada real a_n (HH:mm)",
                    value=cita["llegada_real_hhmm"] or cita["hora_planeada_inicio"],
                    disabled=es_cerrada,
                    key=f"txt_a_{cid}",
                )
                inicio_val = c_i.text_input(
                    "Inicio real I_n (HH:mm)",
                    value=cita["inicio_real_hhmm"] or cita["hora_planeada_inicio"],
                    disabled=es_cerrada,
                    key=f"txt_i_{cid}",
                )
                fin_val = c_f.text_input(
                    "Fin real F_n (HH:mm)",
                    value=cita["fin_real_hhmm"] or cita["hora_planeada_fin"],
                    disabled=es_cerrada,
                    key=f"txt_f_{cid}",
                )

                notas_val = st.text_input(
                    "Observaciones operativas (opcional)",
                    value=cita["notas"] or "",
                    disabled=es_cerrada,
                    key=f"txt_notas_{cid}",
                )

                if not es_cerrada:
                    guardado = st.form_submit_button(
                        "Guardar registro de esta cita",
                        type="secondary",
                    )
                    if guardado:
                        try:
                            guardar_ejecucion_cita(
                                cita_id=cid,
                                estado_final=nuevo_estado,
                                llegada_hhmm=llegada_val,
                                inicio_hhmm=inicio_val if nuevo_estado == "atendida" else None,
                                fin_hhmm=fin_val if nuevo_estado == "atendida" else None,
                                notas=notas_val,
                            )
                            st.success(f"Registro actualizado para {cita['cliente_nombre']}.")
                            st.rerun()
                        except EjecucionError as exc:
                            st.error(str(exc))

    st.divider()
    st.subheader("Cierre de jornada y cálculo de función objetivo Z")

    if es_cerrada:
        ev = panel["evaluacion_guardada"]
        st.success(
            f"La jornada del **{panel['fecha_col']}** está **cerrada** y su evaluación quedó "
            "persistida con el snapshot inmutable de parámetros."
        )
        if ev is not None:
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Z₁ · Espera promedio", f"{ev['z1']:.2f} min")
            m2.metric("Z₂ · Tiempo extra prom.", f"{ev['z2']:.2f} min")
            m3.metric("Z₃ · Inactividad prom.", f"{ev['z3']:.2f} min")
            m4.metric(
                "Z · Función objetivo",
                f"{ev['z_total']:.2f}",
                help=f"Pesos usados: w₁={ev['w1_usado']:g}, w₂={ev['w2_usado']:g}, w₃={ev['w3_usado']:g}",
            )
            if ev["advertencias"]:
                with st.expander("Advertencias registradas al cierre", expanded=True):
                    for adv in ev["advertencias"]:
                        st.warning(adv)
        return

    if not resumen["puede_cerrar"]:
        st.warning(f"Aún no es posible cerrar la jornada: {resumen['motivo_no_cierre']}")
        return

    # Previsualización exacta antes de confirmar el cierre
    try:
        preview = previsualizar_cierre_jornada(fecha_sel.isoformat())
        st.markdown("**Vista previa de indicadores de desempeño antes del cierre:**")
        p1, p2, p3, p4 = st.columns(4)
        p1.metric("Z₁ · Espera promedio", f"{preview.z1_espera_promedio:.2f} min")
        p2.metric("Z₂ · Tiempo extra prom.", f"{preview.z2_extra_promedio:.2f} min")
        p3.metric("Z₃ · Inactividad prom.", f"{preview.z3_inactivo_promedio:.2f} min")
        p4.metric(
            "Z · Función objetivo",
            f"{preview.z_total:.2f}",
            help=f"w₁={preview.w1:g}, w₂={preview.w2:g}, w₃={preview.w3:g}",
        )

        df_cab = pd.DataFrame(
            [
                {
                    "Cabina": f"Cabina {d.cabina_id}",
                    "Citas atendidas": d.citas_atendidas,
                    "Último fin real (min)": round(d.fin_ultimo_real, 1),
                    "Tiempo extra (min)": round(d.tiempo_extra, 1),
                    "Ocupación efectiva U_c (min)": round(d.ocupacion_efectiva, 1),
                    "Disponible T - |B| (min)": round(d.tiempo_disponible, 1),
                    "Inactividad (min)": round(d.tiempo_inactivo, 1),
                }
                for d in preview.detalle_cabinas
            ]
        )
        st.dataframe(df_cab, use_container_width=True, hide_index=True)

        if preview.advertencias:
            for adv in preview.advertencias:
                st.warning(adv)

        if st.button(
            "🔒 Cerrar jornada definitivamente y guardar evaluación Z",
            type="primary",
            key="btn_cerrar_jornada",
        ):
            cerrar_jornada(fecha_sel.isoformat())
            st.success("Jornada cerrada correctamente y evaluación Z guardada en la base de datos.")
            st.rerun()
    except EjecucionError as exc:
        st.error(str(exc))
