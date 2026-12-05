"""Vista de Simulación Monte Carlo y comparación de estrategias (Fase 6)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from db.services.configuracion import (
    ConfiguracionError,
    get_active_parametros,
    update_parametros,
)
from db.services.simulacion import (
    SimulacionError,
    ejecutar_simulacion_jornada,
    listar_corridas_simulacion,
    listar_jornadas_para_simulacion,
)
from ui.components.banner_completitud import render_banner_bloqueo
from ui.components.charts_simulacion import (
    construir_grafico_boxplot_estrategias,
    construir_grafico_componentes_estrategias,
    construir_grafico_distribucion_z_real,
)


def render() -> None:
    st.title("Simulación Monte Carlo y comparación")
    if not render_banner_bloqueo("evaluar"):
        return

    jornadas = listar_jornadas_para_simulacion()
    if not jornadas:
        st.info(
            "Aún no hay jornadas con citas confirmadas para simular. Crea citas en **Agenda** "
            "y ciérralas en **Ejecución del día** para comparar su Z real frente a escenarios simulados."
        )
        return

    opciones_fecha = [j["fecha"] for j in jornadas]
    etiquetas_fecha = {
        j["fecha"]: (
            f"{j['fecha_col']} · Estado: {j['estado']} · "
            f"{j['citas_confirmadas']} citas"
            + (
                f" · Z real = {j['z_real_observado']:.2f}"
                if j["z_real_observado"] is not None
                else " · (sin cierre real aún)"
            )
        )
        for j in jornadas
    }

    fecha_sel = st.selectbox(
        "Seleccionar jornada para simular",
        options=opciones_fecha,
        format_func=lambda f: etiquetas_fecha[f],
        key="sim_fecha_seleccionada",
    )

    params_act = get_active_parametros()
    with st.expander("Parámetros de la corrida Monte Carlo y umbrales percentilares", expanded=True):
        c1, c2, c3, c4, c5 = st.columns(5)
        n_rep_in = c1.number_input(
            "Réplicas (N)",
            min_value=1,
            step=50,
            value=int(params_act["n_replicas"]) if params_act["n_replicas"] is not None else None,
            placeholder="Ej: 500",
            key="sim_n_replicas",
        )
        seed_in = c2.number_input(
            "Semilla (seed)",
            min_value=0,
            step=1,
            value=int(params_act["seed"]) if params_act["seed"] is not None else None,
            placeholder="Ej: 42",
            key="sim_seed",
        )
        u_mf_in = c3.number_input(
            "Muy favorable (≤ P)",
            min_value=0.0,
            max_value=100.0,
            step=5.0,
            format="%.1f",
            value=float(params_act["umbral_muy_favorable"])
            if params_act["umbral_muy_favorable"] is not None
            else None,
            placeholder="Ej: 10",
            key="sim_u_mf",
        )
        u_fav_in = c4.number_input(
            "Favorable (≤ P)",
            min_value=0.0,
            max_value=100.0,
            step=5.0,
            format="%.1f",
            value=float(params_act["umbral_favorable"])
            if params_act["umbral_favorable"] is not None
            else None,
            placeholder="Ej: 35",
            key="sim_u_fav",
        )
        u_sim_in = c5.number_input(
            "Similar (≤ P)",
            min_value=0.0,
            max_value=100.0,
            step=5.0,
            format="%.1f",
            value=float(params_act["umbral_similar"])
            if params_act["umbral_similar"] is not None
            else None,
            placeholder="Ej: 75",
            key="sim_u_sim",
        )

        b1, b2 = st.columns([2, 2])
        ejecutar_btn = b1.button(
            "Ejecutar simulación Monte Carlo",
            type="primary",
            use_container_width=True,
            key="sim_btn_ejecutar",
        )
        guardar_cfg_btn = b2.button(
            "Guardar estos valores en Configuración",
            use_container_width=True,
            key="sim_btn_guardar_cfg",
        )

    if guardar_cfg_btn:
        try:
            update_parametros(
                apertura=params_act["apertura"],
                cierre=params_act["cierre"],
                k=params_act["k"],
                delta=params_act["delta"],
                tau=params_act["tau"],
                grilla_g=params_act["grilla_g"],
                w1=params_act["w1"],
                w2=params_act["w2"],
                w3=params_act["w3"],
                n_replicas=int(n_rep_in) if n_rep_in is not None else None,
                seed=int(seed_in) if seed_in is not None else None,
                umbral_muy_favorable=u_mf_in,
                umbral_favorable=u_fav_in,
                umbral_similar=u_sim_in,
            )
            st.success("Parámetros de simulación guardados en la configuración activa.")
        except ConfiguracionError as err:
            st.error(str(err))

    if ejecutar_btn:
        try:
            salida = ejecutar_simulacion_jornada(
                fecha_sel,
                n_replicas=int(n_rep_in) if n_rep_in is not None else None,
                seed=int(seed_in) if seed_in is not None else None,
                umbral_muy_favorable=u_mf_in,
                umbral_favorable=u_fav_in,
                umbral_similar=u_sim_in,
                persistir=True,
            )
            st.session_state["sim_ultimo_resultado"] = salida
            st.success(
                f"Simulación completada y registrada (Corrida #{salida['corrida_id']} · "
                f"N={salida['parametros_usados']['n_replicas']}, seed={salida['parametros_usados']['seed']})."
            )
        except SimulacionError as err:
            st.error(str(err))

    salida_actual = st.session_state.get("sim_ultimo_resultado")
    if salida_actual and salida_actual["fecha"] == fecha_sel:
        res = salida_actual["resultado"]
        est_real = next((e for e in res.estrategias if e.es_real), res.estrategias[0])
        mejor_est = min(res.estrategias, key=lambda e: e.stats_z.media)

        k1, k2, k3, k4 = st.columns(4)
        k1.metric(
            "Z real observado",
            f"{res.z_real_observado:.2f}" if res.z_real_observado is not None else "Pendiente cierre",
            help="Valor real de Z calculado al cerrar la jornada.",
        )
        k2.metric(
            "Percentil Z real",
            f"P{res.percentil_z_real:.1f}" if res.percentil_z_real is not None else "—",
            help="Porcentaje de réplicas simuladas con Z ≤ Z real (menor percentil = mejor desempeño).",
        )
        k3.metric(
            "Z medio simulado (agenda actual)",
            f"{est_real.stats_z.media:.2f} ± {est_real.stats_z.desv_est:.2f}",
            help=f"Mediana P50 = {est_real.stats_z.p50:.2f}",
        )
        k4.metric(
            "Mejor estrategia promedio",
            mejor_est.nombre,
            delta=f"Z medio = {mejor_est.stats_z.media:.2f}",
            delta_color="off",
        )

        if res.clasificacion_z_real:
            if res.clasificacion_codigo in ("muy_favorable", "favorable"):
                st.success(f"**Diagnóstico de la jornada:** {res.clasificacion_z_real}")
            elif res.clasificacion_codigo == "similar":
                st.info(f"**Diagnóstico de la jornada:** {res.clasificacion_z_real}")
            else:
                st.warning(f"**Diagnóstico de la jornada:** {res.clasificacion_z_real}")

        g1, g2 = st.columns(2)
        with g1:
            st.plotly_chart(construir_grafico_distribucion_z_real(res), use_container_width=True)
        with g2:
            st.plotly_chart(construir_grafico_boxplot_estrategias(res), use_container_width=True)

        st.plotly_chart(construir_grafico_componentes_estrategias(res), use_container_width=True)

        st.subheader("Comparativo estadístico detallado por estrategia factible")
        df_est = pd.DataFrame(
            [
                {
                    "Estrategia": e.nombre,
                    "Citas asignadas": f"{e.citas_programadas}/{e.citas_totales}",
                    "Z medio": round(e.stats_z.media, 2),
                    "Z DE": round(e.stats_z.desv_est, 2),
                    "Z P10": round(e.stats_z.p10, 2),
                    "Z P50 (Mediana)": round(e.stats_z.p50, 2),
                    "Z P90": round(e.stats_z.p90, 2),
                    "Z₁ espera prom. (min)": round(e.stats_z1.media, 2),
                    "Z₂ extra prom. (min)": round(e.stats_z2.media, 2),
                    "Z₃ inactivo prom. (min)": round(e.stats_z3.media, 2),
                    "Asistencia sim. (%)": round(e.tasa_asistencia_prom, 1),
                }
                for e in res.estrategias
            ]
        )
        st.dataframe(df_est, use_container_width=True, hide_index=True)

    # Historial de corridas guardadas en corrida_simulacion para la jornada
    corridas = listar_corridas_simulacion(fecha_sel)
    if corridas:
        st.subheader("Historial de corridas Monte Carlo guardadas para esta jornada")
        df_hist = pd.DataFrame(
            [
                {
                    "Corrida #": c["id"],
                    "Fecha ejecución": c["creado_en"],
                    "Réplicas (N)": c["n_replicas"],
                    "Semilla (seed)": c["seed"],
                    "Z real": (
                        round(c["resumen"]["z_real_observado"], 2)
                        if c["resumen"].get("z_real_observado") is not None
                        else "—"
                    ),
                    "Percentil": (
                        f"P{c['resumen']['percentil_z_real']:.1f}"
                        if c["resumen"].get("percentil_z_real") is not None
                        else "—"
                    ),
                    "Clasificación": c["resumen"].get("clasificacion_z_real") or "—",
                }
                for c in corridas
            ]
        )
        st.dataframe(df_hist, use_container_width=True, hide_index=True)
