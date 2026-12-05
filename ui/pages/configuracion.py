"""Pantalla completa de Configuración del modelo (Fase 1 — Secciones 8.1 a 8.5)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from db.services.configuracion import (
    ConfiguracionError,
    calcular_delta_preview,
    create_buffer,
    create_procedimiento,
    delete_buffer,
    evaluar_completitud,
    get_active_parametros,
    hay_jornadas_abiertas_con_citas,
    list_buffers,
    list_cabinas,
    list_procedimientos,
    set_procedimiento_activo,
    update_buffer,
    update_cabina,
    update_parametros,
    update_procedimiento,
)

CATEGORIAS_BASE = [
    "Depilación láser",
    "Tratamientos faciales",
    "Masajes",
    "Tratamientos corporales",
    "Otra",
]


def _render_tab_completitud() -> None:
    estado = evaluar_completitud()
    params = get_active_parametros()

    st.subheader("Estado de completitud («Parámetros por definir»)")
    st.caption(
        "Ningún parámetro del modelo se inventa automáticamente. Mientras falte algún dato requerido, "
        "la aplicación bloquea la creación de citas y la evaluación de la función objetivo Z."
    )

    col1, col2, col3, col4 = st.columns(4)
    col1.metric(
        "Agendamiento",
        "Habilitado" if estado.listo_para_agendar else "Bloqueado",
    )
    col2.metric(
        "Evaluación (Z)",
        "Habilitada" if estado.listo_para_evaluar else "Bloqueada",
    )
    col3.metric(
        "Procedimientos completos",
        f"{len(estado.procedimientos_completos)} / {estado.procedimientos_activos_total}",
    )
    dur_t = params.get("duracion_jornada_T")
    col4.metric(
        f"Jornada T (v{params['version']})",
        f"{dur_t} min" if dur_t is not None else "Sin definir",
    )

    st.divider()

    if estado.listo_para_evaluar and not estado.procedimientos_incompletos:
        st.success(
            "Todos los parámetros globales y procedimientos activos están completos. "
            "La aplicación está lista para agendar y evaluar jornadas."
        )
    else:
        if estado.faltantes_globales_agendar:
            st.error(
                "**Faltan parámetros globales para agendar (pestaña «Parámetros globales»):**\n"
                + "\n".join(f"- {x}" for x in estado.faltantes_globales_agendar)
            )
        if estado.faltantes_globales_evaluar:
            st.warning(
                "**Faltan parámetros globales para evaluar Z (pestaña «Parámetros globales»):**\n"
                + "\n".join(f"- {x}" for x in estado.faltantes_globales_evaluar)
            )
        if estado.procedimientos_activos_total == 0:
            st.error("No hay procedimientos activos. Activa o crea al menos uno en «Procedimientos».")
        elif estado.procedimientos_incompletos:
            st.warning(
                "**Procedimientos activos con parámetros pendientes (pestaña «Procedimientos»):**"
            )
            df_inc = pd.DataFrame(
                [
                    {
                        "Categoría": p["categoria"],
                        "Procedimiento": p["nombre"],
                        "Campos faltantes": ", ".join(p["faltantes"]),
                    }
                    for p in estado.procedimientos_incompletos
                ]
            )
            st.dataframe(df_inc, use_container_width=True, hide_index=True)


def _render_tab_parametros_globales() -> None:
    params = get_active_parametros()
    jornadas_con_citas = hay_jornadas_abiertas_con_citas()

    st.subheader("Parámetros globales del modelo")
    st.caption(
        f"Versión activa: **v{params['version']}**. Todos los campos vacíos se mantienen sin definir (NULL). "
        "Si ya existen jornadas guardadas con esta versión, guardar cambios creará automáticamente "
        "una nueva versión sin alterar el historial."
    )

    if jornadas_con_citas:
        fechas = ", ".join(f"{j['fecha']} ({j['num_citas']} citas)" for j in jornadas_con_citas)
        st.warning(
            f"Hay jornadas abiertas o en ejecución con citas ya confirmadas ({fechas}). "
            "Los cambios que guardes crearán una nueva versión para futuras jornadas y no alterarán "
            "el snapshot de las jornadas ya iniciadas."
        )

    with st.form("form_parametros_globales"):
        st.markdown("#### Horario de la jornada (formato 24 h `HH:mm`)")
        c1, c2, c3 = st.columns(3)
        apertura_in = c1.text_input(
            "Hora de apertura (HH:mm)",
            value=params["apertura"] or "",
            placeholder="Ej: 08:00",
            help="Instante t = 0 del modelo matemático. Formato 24 horas (HH:mm).",
        )
        cierre_in = c2.text_input(
            "Hora de cierre (HH:mm)",
            value=params["cierre"] or "",
            placeholder="Ej: 18:00",
            help="Define la duración total T = cierre − apertura en minutos.",
        )
        grilla_in = c3.number_input(
            "Grilla de inicio g (min)",
            min_value=1,
            step=1,
            value=int(params["grilla_g"]) if params["grilla_g"] is not None else None,
            placeholder="Ej: 5 o 10",
            help=(
                "Separación entre horas candidatas de inicio dentro de cada hueco libre. "
                "Una grilla más fina evalúa más posiciones; una más gruesa da horarios más ordenados."
            ),
        )

        st.markdown("#### Parámetros del bloque reservado Δ y puntualidad")
        c4, c5, c6 = st.columns(3)
        k_in = c4.number_input(
            "Factor de seguridad k (adimensional)",
            min_value=0.0,
            step=0.1,
            format="%.3f",
            value=float(params["k"]) if params["k"] is not None else None,
            placeholder="Sin definir",
            help=(
                "Multiplica la desviación estándar σ en Δ = ρ + μ + k·σ + m·δ. "
                "k alto → bloques más largos: protege de retrasos (reduce Z1 y Z2) pero aumenta inactividad (Z3)."
            ),
        )
        delta_in = c5.number_input(
            "Margen de higienización láser δ (min)",
            min_value=0.0,
            step=1.0,
            format="%.2f",
            value=float(params["delta"]) if params["delta"] is not None else None,
            placeholder="Sin definir",
            help=(
                "Tiempo fijo de higienización y traslado de la máquina láser tras cada uso (m_i = 1). "
                "Solo suma en procedimientos que requieren máquina."
            ),
        )
        tau_in = c6.number_input(
            "Tolerancia máxima de retraso τ (min)",
            min_value=0.0,
            step=1.0,
            format="%.2f",
            value=float(params["tau"]) if params["tau"] is not None else None,
            placeholder="Sin definir",
            help=(
                "Si el desfase de llegada d_n > τ, la cita se cancela por tolerancia y no se atiende. "
                "τ alto reduce cancelaciones pero puede propagar retrasos a citas posteriores."
            ),
        )

        st.markdown("#### Pesos de la función objetivo Z = w₁·Z₁ + w₂·Z₂ + w₃·Z₃")
        c7, c8, c9 = st.columns(3)
        w1_in = c7.number_input(
            "Peso espera promedio del cliente w₁",
            min_value=0.0,
            step=0.1,
            format="%.3f",
            value=float(params["w1"]) if params["w1"] is not None else None,
            placeholder="Sin definir",
            help="Penaliza la espera promedio del cliente Z₁ (minutos). Aumentarlo prioriza puntualidad.",
        )
        w2_in = c8.number_input(
            "Peso tiempo extra promedio w₂",
            min_value=0.0,
            step=0.1,
            format="%.3f",
            value=float(params["w2"]) if params["w2"] is not None else None,
            placeholder="Sin definir",
            help="Penaliza trabajar después de la hora de cierre T (Z₂, minutos por cabina).",
        )
        w3_in = c9.number_input(
            "Peso tiempo inactivo promedio w₃",
            min_value=0.0,
            step=0.1,
            format="%.3f",
            value=float(params["w3"]) if params["w3"] is not None else None,
            placeholder="Sin definir",
            help=(
                "Penaliza el tiempo inactivo promedio Z₃ = (1/3)·Σ(T − U_c). "
                "Recuerda que Z₃ suele tener mayor magnitud en minutos que Z₁."
            ),
        )

        st.markdown("#### Parámetros de Simulación Monte Carlo y umbrales percentilares")
        s1, s2 = st.columns(2)
        n_replicas_in = s1.number_input(
            "Número de réplicas (N)",
            min_value=1,
            step=50,
            value=int(params["n_replicas"]) if params["n_replicas"] is not None else None,
            placeholder="Sin definir (ej. 500)",
            help="Cantidad de escenarios estocásticos Monte Carlo por estrategia.",
        )
        seed_in = s2.number_input(
            "Semilla determinista (seed)",
            min_value=0,
            step=1,
            value=int(params["seed"]) if params["seed"] is not None else None,
            placeholder="Sin definir (ej. 42)",
            help="Garantiza reproducibilidad exacta de la simulación.",
        )

        u1, u2, u3 = st.columns(3)
        umbral_mf_in = u1.number_input(
            "Umbral 'Muy favorable' (percentil ≤)",
            min_value=0.0,
            max_value=100.0,
            step=5.0,
            format="%.1f",
            value=float(params["umbral_muy_favorable"]) if params["umbral_muy_favorable"] is not None else None,
            placeholder="Sin definir (ej. 10)",
            help="Si Z real está en o por debajo de este percentil, el desempeño es muy favorable.",
        )
        umbral_fav_in = u2.number_input(
            "Umbral 'Favorable' (percentil ≤)",
            min_value=0.0,
            max_value=100.0,
            step=5.0,
            format="%.1f",
            value=float(params["umbral_favorable"]) if params["umbral_favorable"] is not None else None,
            placeholder="Sin definir (ej. 35)",
            help="Corte superior para clasificar la jornada como favorable.",
        )
        umbral_sim_in = u3.number_input(
            "Umbral 'Similar' (percentil ≤)",
            min_value=0.0,
            max_value=100.0,
            step=5.0,
            format="%.1f",
            value=float(params["umbral_similar"]) if params["umbral_similar"] is not None else None,
            placeholder="Sin definir (ej. 75)",
            help="Por encima de este percentil, el Z real se considera desfavorable.",
        )

        confirmar_cambio = True
        if jornadas_con_citas:
            confirmar_cambio = st.checkbox(
                "Confirmo que deseo guardar una nueva versión de parámetros habiendo jornadas con citas activas.",
                value=False,
            )

        guardado = st.form_submit_button("Guardar parámetros globales", type="primary")
        if guardado:
            if not confirmar_cambio:
                st.error("Marca la casilla de confirmación antes de guardar los cambios.")
            else:
                try:
                    nuevo = update_parametros(
                        apertura=apertura_in,
                        cierre=cierre_in,
                        k=k_in,
                        delta=delta_in,
                        tau=tau_in,
                        grilla_g=int(grilla_in) if grilla_in is not None else None,
                        w1=w1_in,
                        w2=w2_in,
                        w3=w3_in,
                        n_replicas=int(n_replicas_in) if n_replicas_in is not None else None,
                        seed=int(seed_in) if seed_in is not None else None,
                        umbral_muy_favorable=umbral_mf_in,
                        umbral_favorable=umbral_fav_in,
                        umbral_similar=umbral_sim_in,
                    )
                    st.success(
                        f"Parámetros guardados correctamente (versión v{nuevo['version']})."
                    )
                    st.rerun()
                except ConfiguracionError as err:
                    st.error(str(err))


def _render_tab_buffers() -> None:
    params = get_active_parametros()
    buffers = list_buffers()

    st.subheader("Bloques buffer fijos de la jornada (B)")
    st.caption(
        "Franjas no asignables para citas en ninguna cabina (por ejemplo, almuerzo o desinfección general). "
        "Los buffers aplican en formato 24 h HH:mm dentro del horario de la jornada."
    )

    if not params["apertura"] or not params["cierre"]:
        st.info(
            "Define primero la **hora de apertura** y la **hora de cierre** en la pestaña "
            "«Parámetros globales» para poder agregar bloques buffer."
        )
        return

    st.caption(
        f"Jornada actual: **{params['apertura']} – {params['cierre']}** "
        f"(T = {params['duracion_jornada_T']} min)."
    )

    if buffers:
        df_b = pd.DataFrame(
            [
                {
                    "Etiqueta": b["etiqueta"],
                    "Inicio": b["hora_inicio"],
                    "Fin": b["hora_fin"],
                    "Duración (min)": b["duracion_min"],
                    "Minutos desde apertura": f"[{b['inicio_desde_apertura']}, {b['fin_desde_apertura']}]",
                }
                for b in buffers
            ]
        )
        st.dataframe(df_b, use_container_width=True, hide_index=True)

        st.markdown("#### Editar o eliminar un bloque buffer")
        opciones = {
            f"{b['etiqueta']} ({b['hora_inicio']} – {b['hora_fin']})": b for b in buffers
        }
        sel_label = st.selectbox("Selecciona un bloque buffer", list(opciones.keys()))
        sel_buf = opciones[sel_label]

        with st.form("form_editar_buffer"):
            c1, c2, c3 = st.columns(3)
            e_ini = c1.text_input("Inicio (HH:mm)", value=sel_buf["hora_inicio"])
            e_fin = c2.text_input("Fin (HH:mm)", value=sel_buf["hora_fin"])
            e_etiq = c3.text_input("Etiqueta", value=sel_buf["etiqueta"])
            col_btn1, col_btn2 = st.columns(2)
            btn_upd = col_btn1.form_submit_button("Actualizar buffer")
            btn_del = col_btn2.form_submit_button("Eliminar buffer")

            if btn_upd:
                try:
                    update_buffer(
                        sel_buf["id"],
                        hora_inicio=e_ini,
                        hora_fin=e_fin,
                        etiqueta=e_etiq,
                    )
                    st.success("Bloque buffer actualizado.")
                    st.rerun()
                except ConfiguracionError as err:
                    st.error(str(err))
            if btn_del:
                try:
                    delete_buffer(sel_buf["id"])
                    st.success("Bloque buffer eliminado.")
                    st.rerun()
                except ConfiguracionError as err:
                    st.error(str(err))
    else:
        st.info("No hay bloques buffer configurados todavía.")

    st.markdown("#### Agregar nuevo bloque buffer")
    with st.form("form_nuevo_buffer"):
        c1, c2, c3 = st.columns(3)
        n_ini = c1.text_input("Inicio (HH:mm)", placeholder="Ej: 12:00")
        n_fin = c2.text_input("Fin (HH:mm)", placeholder="Ej: 13:00")
        n_etiq = c3.text_input("Etiqueta", placeholder="Ej: Almuerzo")
        if st.form_submit_button("Agregar bloque buffer", type="primary"):
            try:
                create_buffer(hora_inicio=n_ini, hora_fin=n_fin, etiqueta=n_etiq)
                st.success("Bloque buffer agregado correctamente.")
                st.rerun()
            except ConfiguracionError as err:
                st.error(str(err))


def _render_tab_procedimientos() -> None:
    params = get_active_parametros()
    procs = list_procedimientos(solo_activos=False)

    st.subheader("Catálogo de procedimientos y cálculo en vivo de Δ")
    st.caption(
        "Fórmula del bloque reservado: **Δᵢ = ρᵢ + μᵢ + k·σᵢ + mᵢ·δ** (redondeado hacia arriba al minuto entero). "
        "Desactivar un procedimiento lo oculta al agendar pero conserva su historial."
    )

    df_procs = pd.DataFrame(
        [
            {
                "Estado": "Activo" if p["activo"] else "Inactivo",
                "Categoría": p["categoria"],
                "Procedimiento": p["nombre"],
                "μ (min)": p["mu"],
                "σ (min)": "Sin definir" if p["sigma"] is None else p["sigma"],
                "ρ (min)": "Sin definir" if p["rho"] is None else p["rho"],
                "Máquina láser": "Sí" if p["requiere_maquina"] else "No",
                "Δ reservado (min)": (
                    f"{p['delta_redondeado']} min"
                    if p["delta_calculable"]
                    else "Incompleto"
                ),
                "Desglose Δ": p["delta_desglose"],
            }
            for p in procs
        ]
    )
    st.dataframe(df_procs, use_container_width=True, hide_index=True)

    st.divider()
    col_edit, col_new = st.columns(2)

    with col_edit:
        st.markdown("#### Editar procedimiento existente")
        if procs:
            mapa = {
                f"{p['nombre']} ({'Activo' if p['activo'] else 'Inactivo'})": p
                for p in procs
            }
            sel_nombre = st.selectbox("Selecciona un procedimiento", list(mapa.keys()))
            sel = mapa[sel_nombre]

            with st.form(f"form_editar_proc_{sel['id']}"):
                e_nombre = st.text_input("Nombre", value=sel["nombre"])
                e_cat = st.text_input("Categoría", value=sel["categoria"])
                c1, c2, c3 = st.columns(3)
                e_mu = c1.number_input(
                    "μ nominal (min)",
                    min_value=0.1,
                    step=1.0,
                    format="%.2f",
                    value=float(sel["mu"]),
                )
                e_sigma = c2.number_input(
                    "σ desv. estándar (min)",
                    min_value=0.0,
                    step=0.5,
                    format="%.2f",
                    value=float(sel["sigma"]) if sel["sigma"] is not None else None,
                    placeholder="Sin definir",
                )
                e_rho = c3.number_input(
                    "ρ alistamiento (min)",
                    min_value=0.0,
                    step=1.0,
                    format="%.2f",
                    value=float(sel["rho"]) if sel["rho"] is not None else None,
                    placeholder="Sin definir",
                )
                c4, c5 = st.columns(2)
                e_maq = c4.checkbox("Requiere máquina láser (m = 1)", value=sel["requiere_maquina"])
                e_act = c5.checkbox("Procedimiento activo", value=sel["activo"])

                preview = calcular_delta_preview(
                    mu=e_mu,
                    sigma=e_sigma,
                    rho=e_rho,
                    requiere_maquina=e_maq,
                    k=params["k"],
                    delta=params["delta"],
                )
                if preview.calculable:
                    st.info(f"Vista previa: {preview.desglose}")
                else:
                    st.warning(f"Vista previa: {preview.desglose}")

                if st.form_submit_button("Guardar cambios", type="primary"):
                    try:
                        update_procedimiento(
                            sel["id"],
                            nombre=e_nombre,
                            categoria=e_cat,
                            mu=e_mu,
                            sigma=e_sigma,
                            rho=e_rho,
                            requiere_maquina=e_maq,
                            activo=e_act,
                        )
                        st.success(f"Procedimiento '{e_nombre}' actualizado.")
                        st.rerun()
                    except ConfiguracionError as err:
                        st.error(str(err))

            accion_txt = "Desactivar procedimiento" if sel["activo"] else "Reactivar procedimiento"
            if st.button(accion_txt, key=f"toggle_proc_{sel['id']}"):
                set_procedimiento_activo(sel["id"], not sel["activo"])
                st.rerun()

    with col_new:
        st.markdown("#### Agregar nuevo procedimiento")
        with st.form("form_nuevo_proc"):
            n_nombre = st.text_input("Nombre del procedimiento", placeholder="Ej: Hydrafacial")
            cat_sel = st.selectbox("Categoría", CATEGORIAS_BASE)
            cat_otra = st.text_input(
                "Especifica la categoría (solo si elegiste 'Otra')",
                placeholder="Ej: Estética avanzada",
            )
            c1, c2, c3 = st.columns(3)
            n_mu = c1.number_input(
                "μ nominal (min)",
                min_value=0.1,
                step=1.0,
                format="%.2f",
                value=None,
                placeholder="Obligatorio",
            )
            n_sigma = c2.number_input(
                "σ desv. estándar (min)",
                min_value=0.0,
                step=0.5,
                format="%.2f",
                value=None,
                placeholder="Sin definir",
            )
            n_rho = c3.number_input(
                "ρ alistamiento (min)",
                min_value=0.0,
                step=1.0,
                format="%.2f",
                value=None,
                placeholder="Sin definir",
            )
            n_maq = st.checkbox("Requiere máquina láser (m = 1)", value=False)

            if st.form_submit_button("Crear procedimiento", type="primary"):
                categoria_final = cat_otra.strip() if cat_sel == "Otra" else cat_sel
                try:
                    create_procedimiento(
                        nombre=n_nombre,
                        categoria=categoria_final,
                        mu=n_mu,
                        sigma=n_sigma,
                        rho=n_rho,
                        requiere_maquina=n_maq,
                        activo=True,
                    )
                    st.success(f"Procedimiento '{n_nombre}' creado.")
                    st.rerun()
                except ConfiguracionError as err:
                    st.error(str(err))


def _render_tab_cabinas() -> None:
    cabinas = list_cabinas()

    st.subheader("Cabinas y colaboradoras")
    st.caption(
        "El centro opera con 3 cabinas idénticas (C = {1, 2, 3}), todas capacitadas para cualquier procedimiento. "
        "El nombre de la colaboradora es informativo."
    )

    with st.form("form_cabinas"):
        entradas: list[tuple[int, str, str]] = []
        for cab in cabinas:
            c1, c2 = st.columns(2)
            nom = c1.text_input(
                f"Nombre de la cabina #{cab['id']}",
                value=cab["nombre"],
                key=f"cab_nom_{cab['id']}",
            )
            colab = c2.text_input(
                f"Colaboradora asignada (Cabina #{cab['id']})",
                value=cab["colaboradora"] or "",
                placeholder="Sin asignar",
                key=f"cab_col_{cab['id']}",
            )
            entradas.append((cab["id"], nom, colab))

        if st.form_submit_button("Guardar cabinas", type="primary"):
            try:
                for cab_id, nom, colab in entradas:
                    update_cabina(cab_id, nombre=nom, colaboradora=colab)
                st.success("Información de cabinas actualizada.")
                st.rerun()
            except ConfiguracionError as err:
                st.error(str(err))


def render() -> None:
    st.title("Configuración del modelo")

    tab_comp, tab_glob, tab_buf, tab_proc, tab_cab = st.tabs(
        [
            "Estado de completitud",
            "Parámetros globales",
            "Bloques buffer (B)",
            "Procedimientos",
            "Cabinas y colaboradoras",
        ]
    )

    with tab_comp:
        _render_tab_completitud()
    with tab_glob:
        _render_tab_parametros_globales()
    with tab_buf:
        _render_tab_buffers()
    with tab_proc:
        _render_tab_procedimientos()
    with tab_cab:
        _render_tab_cabinas()
