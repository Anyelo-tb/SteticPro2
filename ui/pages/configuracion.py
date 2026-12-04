"""Pantalla completa de Configuración (Secciones 8.1–8.5 de SPEC.md)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from db.database import DEFAULT_DB_PATH, get_connection
from db.services.configuracion import (
    ValidationError,
    actualizar_buffer,
    actualizar_cabina,
    actualizar_parametros_globales,
    actualizar_procedimiento,
    agregar_buffer,
    calcular_preview_delta,
    cambiar_estado_procedimiento,
    crear_procedimiento,
    eliminar_buffer,
    evaluar_completitud,
    hay_jornadas_abiertas_con_citas,
    listar_cabinas,
    listar_procedimientos,
    obtener_parametros_actuales,
)


def _formatear_opcional(valor: float | int | None, sufijo: str = "") -> str:
    if valor is None:
        return "Sin definir"
    if isinstance(valor, float) and valor.is_integer():
        return f"{int(valor)}{sufijo}"
    return f"{valor}{sufijo}"


def _render_tab_completitud(estado: dict, params: dict, jornadas_activas: list) -> None:
    st.subheader("Parámetros por definir")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric(
        "Estado para agendar",
        "Habilitado" if estado["puede_agendar"] else "Bloqueado",
    )
    c2.metric(
        "Estado para evaluar (Z)",
        "Habilitado" if estado["puede_evaluar"] else "Bloqueado",
    )
    c3.metric(
        "Procedimientos listos",
        f"{len(estado['procedimientos_listos'])} / {estado['total_activos']}",
    )
    c4.metric("Versión de parámetros", f"v{estado['version']}")

    if jornadas_activas:
        fechas = ", ".join(
            f"{j['fecha']} ({j['citas_confirmadas']} citas)" for j in jornadas_activas
        )
        st.warning(
            f"Existen jornadas abiertas o en ejecución con citas confirmadas: {fechas}. "
            "Cualquier cambio de configuración creará una nueva versión para no alterar el snapshot de esas jornadas."
        )

    if estado["puede_agendar"] and estado["puede_evaluar"]:
        st.success(
            "Todos los parámetros globales requeridos para agendar y evaluar están definidos."
        )
    else:
        col_a, col_e = st.columns(2)
        with col_a:
            st.markdown("#### Pendientes para agendar")
            if not estado["faltantes_agendar"]:
                st.success("Sin pendientes para agendar.")
            else:
                for item in estado["faltantes_agendar"]:
                    st.markdown(f"- **{item['seccion']}:** {item['descripcion']}")
        with col_e:
            st.markdown("#### Pendientes adicionales para evaluar Z")
            ag_campos = {(f["campo"], f["descripcion"]) for f in estado["faltantes_agendar"]}
            adicionales = [
                f
                for f in estado["faltantes_evaluar"]
                if (f["campo"], f["descripcion"]) not in ag_campos
            ]
            if not adicionales and not estado["faltantes_agendar"]:
                st.success("Sin pendientes para evaluar.")
            elif not adicionales:
                st.info("Completa primero los pendientes de agendamiento.")
            else:
                for item in adicionales:
                    st.markdown(f"- **{item['seccion']}:** {item['descripcion']}")

    if estado["procedimientos_incompletos"]:
        st.markdown("#### Procedimientos activos con σ o ρ pendientes")
        df_inc = pd.DataFrame(
            [
                {
                    "Categoría": p["categoria"],
                    "Procedimiento": p["nombre"],
                    "Parámetros faltantes": ", ".join(p["faltantes"]),
                }
                for p in estado["procedimientos_incompletos"]
            ]
        )
        st.dataframe(df_inc, use_container_width=True, hide_index=True)

    st.markdown("#### Resumen de parámetros vigentes")
    resumen = [
        ("Apertura", params["apertura"] or "Sin definir"),
        ("Cierre", params["cierre"] or "Sin definir"),
        (
            "Duración de jornada T",
            f"{params['duracion_jornada_T']} min ({params['duracion_jornada_T'] / 60:.2f} h)"
            if params["duracion_jornada_T"] is not None
            else "Sin definir",
        ),
        ("Factor de seguridad k", _formatear_opcional(params["k"])),
        ("Higienización láser δ", _formatear_opcional(params["delta"], " min")),
        ("Tolerancia retraso τ", _formatear_opcional(params["tau"], " min")),
        ("Grilla de tiempo g", _formatear_opcional(params["grilla_g"], " min")),
        (
            "Pesos (w1, w2, w3)",
            f"({_formatear_opcional(params['w1'])}, "
            f"{_formatear_opcional(params['w2'])}, "
            f"{_formatear_opcional(params['w3'])})",
        ),
        ("Bloques buffer B", str(len(params["buffers"]))),
    ]
    st.dataframe(
        pd.DataFrame(resumen, columns=["Parámetro", "Valor actual"]),
        use_container_width=True,
        hide_index=True,
    )


def _render_tab_parametros_globales(params: dict, jornadas_activas: list) -> None:
    st.subheader("Parámetros globales del modelo")
    st.caption(
        "Todos los campos nacen vacíos hasta que los definas. "
        "Las horas se ingresan en formato 24 h (HH:mm) y las duraciones en minutos."
    )

    with st.form("form_parametros_globales"):
        st.markdown("**Horario de operación (define T = cierre − apertura)**")
        c_ap, c_ci = st.columns(2)
        with c_ap:
            apertura = st.text_input(
                "Hora de apertura (HH:mm)",
                value=params["apertura"] or "",
                placeholder="Ej: 08:00",
                help="Instante t = 0 del modelo. Formato 24 horas (HH:mm).",
            )
        with c_ci:
            cierre = st.text_input(
                "Hora de cierre (HH:mm)",
                value=params["cierre"] or "",
                placeholder="Ej: 18:00",
                help="Define la duración total T de la jornada (cierre − apertura). Debe ser posterior a la apertura.",
            )

        st.divider()
        st.markdown("**Parámetros del bloque reservado y de la grilla**")
        c_k, c_delta, c_g = st.columns(3)
        with c_k:
            k_val = st.number_input(
                "Factor de seguridad k (adimensional)",
                min_value=0.0,
                step=0.1,
                value=float(params["k"]) if params["k"] is not None else None,
                placeholder="Ej: 1.0",
                help="Multiplica σ en Δ_i = ρ_i + μ_i + k·σ_i + m_i·δ. Un k alto crea bloques más largos: protege contra retrasos (baja Z1/Z2), pero aumenta el tiempo inactivo (Z3).",
            )
        with c_delta:
            delta_val = st.number_input(
                "Margen higienización máquina láser δ (min)",
                min_value=0.0,
                step=1.0,
                value=float(params["delta"]) if params["delta"] is not None else None,
                placeholder="Ej: 5",
                help="Tiempo fijo de higienización de la máquina depiladora láser tras cada uso. Solo suma cuando el procedimiento usa máquina (m_i = 1).",
            )
        with c_g:
            g_val = st.number_input(
                "Grilla de tiempo g (min)",
                min_value=1,
                step=1,
                value=int(params["grilla_g"]) if params["grilla_g"] is not None else None,
                placeholder="Ej: 5",
                help="Paso en minutos para los inicios candidatos s_n de las citas. Una grilla más fina ofrece más franjas factibles.",
            )

        st.divider()
        st.markdown("**Parámetros de ejecución y función objetivo (Z = w1·Z1 + w2·Z2 + w3·Z3)**")
        c_tau, c_w1, c_w2, c_w3 = st.columns(4)
        with c_tau:
            tau_val = st.number_input(
                "Tolerancia de retraso τ (min)",
                min_value=0.0,
                step=1.0,
                value=float(params["tau"]) if params["tau"] is not None else None,
                placeholder="Ej: 10",
                help="Retraso máximo permitido del cliente (d_n ≤ τ). Si supera τ, la cita se cancela y no entra en Z1.",
            )
        with c_w1:
            w1_val = st.number_input(
                "Peso w1 — Espera cliente (Z1)",
                min_value=0.0,
                step=0.1,
                value=float(params["w1"]) if params["w1"] is not None else None,
                placeholder="Sin definir",
                help="Pondera la espera promedio de los clientes atendidos (minutos). Mayor w1 prioriza atención puntual.",
            )
        with c_w2:
            w2_val = st.number_input(
                "Peso w2 — Tiempo extra (Z2)",
                min_value=0.0,
                step=0.1,
                value=float(params["w2"]) if params["w2"] is not None else None,
                placeholder="Sin definir",
                help="Pondera el tiempo extra promedio después del cierre T por cabina (minutos).",
            )
        with c_w3:
            w3_val = st.number_input(
                "Peso w3 — Inactividad (Z3)",
                min_value=0.0,
                step=0.1,
                value=float(params["w3"]) if params["w3"] is not None else None,
                placeholder="Sin definir",
                help="Pondera el tiempo inactivo promedio de las colaboradoras (T − U_c). Recuerda que Z3 suele tener magnitud mayor que Z1.",
            )

        confirmar_cambio = True
        if jornadas_activas:
            confirmar_cambio = st.checkbox(
                "Confirmo actualizar la configuración aunque existan jornadas abiertas con citas (se creará una nueva versión para proteger el historial).",
                value=False,
            )

        enviado = st.form_submit_button("Guardar parámetros globales", type="primary")
        if enviado:
            if jornadas_activas and not confirmar_cambio:
                st.error(
                    "Marca la casilla de confirmación antes de guardar cambios con jornadas abiertas."
                )
            else:
                try:
                    with get_connection(DEFAULT_DB_PATH) as conn:
                        actualizado = actualizar_parametros_globales(
                            conn,
                            apertura=apertura,
                            cierre=cierre,
                            k=k_val,
                            delta=delta_val,
                            tau=tau_val,
                            grilla_g=g_val,
                            w1=w1_val,
                            w2=w2_val,
                            w3=w3_val,
                        )
                    st.success(
                        f"Parámetros guardados correctamente (versión v{actualizado['version']})."
                    )
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))


def _render_tab_buffers(params: dict) -> None:
    st.subheader("Bloques buffer fijos (B)")
    st.caption(
        "Franjas no asignables dentro de la jornada (por ejemplo, almuerzo o desinfección general). "
        "Ninguna cita puede solaparse con estos bloques."
    )

    buffers = params["buffers"]
    if buffers:
        df_buf = pd.DataFrame(
            [
                {
                    "Etiqueta": b["etiqueta"],
                    "Inicio (HH:mm)": b["hora_inicio"],
                    "Fin (HH:mm)": b["hora_fin"],
                    "Duración (min)": b["duracion_min"],
                }
                for b in buffers
            ]
        )
        st.dataframe(df_buf, use_container_width=True, hide_index=True)
    else:
        st.info("No hay bloques buffer configurados todavía.")

    col_add, col_edit = st.columns(2)
    with col_add:
        st.markdown("#### Agregar nuevo bloque buffer")
        with st.form("form_agregar_buffer", clear_on_submit=True):
            etiqueta = st.text_input("Etiqueta", placeholder="Ej: Almuerzo")
            c1, c2 = st.columns(2)
            hora_inicio = c1.text_input("Hora inicio (HH:mm)", placeholder="Ej: 12:00")
            hora_fin = c2.text_input("Hora fin (HH:mm)", placeholder="Ej: 13:00")
            if st.form_submit_button("Agregar buffer", type="primary"):
                try:
                    with get_connection(DEFAULT_DB_PATH) as conn:
                        agregar_buffer(
                            conn,
                            hora_inicio=hora_inicio,
                            hora_fin=hora_fin,
                            etiqueta=etiqueta,
                        )
                    st.success("Bloque buffer agregado.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))

    with col_edit:
        st.markdown("#### Editar o eliminar bloque existente")
        if not buffers:
            st.caption("Agrega primero un bloque buffer para poder editarlo o eliminarlo.")
        else:
            opciones = {
                f"{b['etiqueta']} ({b['hora_inicio']}–{b['hora_fin']})": b for b in buffers
            }
            seleccion_key = st.selectbox(
                "Selecciona un bloque buffer",
                options=list(opciones.keys()),
                key="sel_buffer_editar",
            )
            buf = opciones[seleccion_key]
            with st.form(f"form_editar_buffer_{buf['id']}"):
                ed_etiqueta = st.text_input("Etiqueta", value=buf["etiqueta"])
                c1, c2 = st.columns(2)
                ed_ini = c1.text_input("Hora inicio (HH:mm)", value=buf["hora_inicio"])
                ed_fin = c2.text_input("Hora fin (HH:mm)", value=buf["hora_fin"])
                b_col1, b_col2 = st.columns(2)
                guardar = b_col1.form_submit_button("Guardar cambios", type="primary")
                eliminar = b_col2.form_submit_button("Eliminar bloque")

                if guardar:
                    try:
                        with get_connection(DEFAULT_DB_PATH) as conn:
                            actualizar_buffer(
                                conn,
                                int(buf["id"]),
                                hora_inicio=ed_ini,
                                hora_fin=ed_fin,
                                etiqueta=ed_etiqueta,
                            )
                        st.success("Bloque buffer actualizado.")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(str(exc))
                if eliminar:
                    try:
                        with get_connection(DEFAULT_DB_PATH) as conn:
                            eliminar_buffer(conn, int(buf["id"]))
                        st.success("Bloque buffer eliminado.")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(str(exc))


def _render_tab_procedimientos(params: dict) -> None:
    st.subheader("Catálogo de procedimientos y vista previa de Δ")
    st.caption(
        "Fórmula del bloque reservado: Δ_i = ρ_i + μ_i + k·σ_i + m_i·δ, redondeado hacia arriba al minuto entero. "
        "Desactivar un procedimiento lo oculta al agendar sin borrar su historial."
    )

    with get_connection(DEFAULT_DB_PATH) as conn:
        procs = listar_procedimientos(conn, solo_activos=False)

    filas = []
    for p in procs:
        prev = calcular_preview_delta(p, params)
        if prev["calculable"]:
            d = prev["desglose"]
            texto_delta = (
                f"{prev['delta_redondeado']} min "
                f"(exacto: {prev['delta_exacto']} = "
                f"ρ {d['rho']} + μ {d['mu']} + k·σ {d['k_por_sigma']} + m·δ {d['m_por_delta']})"
            )
        else:
            texto_delta = f"Incompleto (falta: {', '.join(prev['faltantes'])})"

        filas.append(
            {
                "Categoría": p["categoria"],
                "Procedimiento": p["nombre"],
                "μ (min)": p["mu"],
                "σ (min)": p["sigma"] if p["sigma"] is not None else "Sin definir",
                "ρ (min)": p["rho"] if p["rho"] is not None else "Sin definir",
                "Máquina láser": "Sí" if p["requiere_maquina"] else "No",
                "Estado": "Activo" if p["activo"] else "Inactivo",
                "Δ calculado en vivo": texto_delta,
            }
        )

    st.dataframe(pd.DataFrame(filas), use_container_width=True, hide_index=True)

    col_edit, col_new = st.columns(2)

    with col_edit:
        st.markdown("#### Editar procedimiento existente")
        if procs:
            opciones = {
                f"[{p['categoria']}] {p['nombre']}"
                + ("" if p["activo"] else " (Inactivo)"): p
                for p in procs
            }
            clave_sel = st.selectbox(
                "Selecciona un procedimiento",
                options=list(opciones.keys()),
                key="sel_proc_editar",
            )
            p_sel = opciones[clave_sel]

            with st.form(f"form_editar_proc_{p_sel['id']}"):
                ed_nombre = st.text_input("Nombre", value=p_sel["nombre"])
                ed_cat = st.text_input("Categoría", value=p_sel["categoria"])
                c1, c2, c3 = st.columns(3)
                ed_mu = c1.number_input(
                    "μ media (min)",
                    min_value=0.1,
                    step=1.0,
                    value=float(p_sel["mu"]),
                )
                ed_sigma = c2.number_input(
                    "σ desv. est. (min)",
                    min_value=0.0,
                    step=0.5,
                    value=float(p_sel["sigma"]) if p_sel["sigma"] is not None else None,
                    placeholder="Sin definir",
                )
                ed_rho = c3.number_input(
                    "ρ alistamiento (min)",
                    min_value=0.0,
                    step=1.0,
                    value=float(p_sel["rho"]) if p_sel["rho"] is not None else None,
                    placeholder="Sin definir",
                )
                c_m, c_a = st.columns(2)
                ed_maq = c_m.checkbox(
                    "Requiere máquina láser (m = 1)",
                    value=bool(p_sel["requiere_maquina"]),
                )
                ed_act = c_a.checkbox("Activo", value=bool(p_sel["activo"]))

                prev_ed = calcular_preview_delta(
                    {
                        "mu": ed_mu,
                        "sigma": ed_sigma,
                        "rho": ed_rho,
                        "requiere_maquina": ed_maq,
                    },
                    params,
                )
                if prev_ed["calculable"]:
                    d = prev_ed["desglose"]
                    st.info(
                        f"**Vista previa Δ:** {prev_ed['delta_redondeado']} min "
                        f"(exacto {prev_ed['delta_exacto']} min = "
                        f"ρ {d['rho']} + μ {d['mu']} + k·σ {d['k_por_sigma']} + m·δ {d['m_por_delta']})"
                    )
                else:
                    st.warning(
                        f"No se puede calcular Δ aún. Falta: {', '.join(prev_ed['faltantes'])}."
                    )

                btn1, btn2 = st.columns(2)
                guardar = btn1.form_submit_button("Guardar cambios", type="primary")
                toggle_txt = (
                    "Desactivar procedimiento"
                    if p_sel["activo"]
                    else "Reactivar procedimiento"
                )
                toggle = btn2.form_submit_button(toggle_txt)

                if guardar:
                    try:
                        with get_connection(DEFAULT_DB_PATH) as conn:
                            actualizar_procedimiento(
                                conn,
                                int(p_sel["id"]),
                                nombre=ed_nombre,
                                categoria=ed_cat,
                                mu=ed_mu,
                                sigma=ed_sigma,
                                rho=ed_rho,
                                requiere_maquina=ed_maq,
                                activo=ed_act,
                            )
                        st.success("Procedimiento actualizado.")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(str(exc))

                if toggle:
                    try:
                        with get_connection(DEFAULT_DB_PATH) as conn:
                            cambiar_estado_procedimiento(
                                conn, int(p_sel["id"]), not p_sel["activo"]
                            )
                        st.success("Estado del procedimiento actualizado.")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(str(exc))

    with col_new:
        st.markdown("#### Agregar nuevo procedimiento")
        with st.form("form_nuevo_proc", clear_on_submit=True):
            n_nombre = st.text_input("Nombre", placeholder="Ej: Hydrafacial")
            n_cat = st.text_input("Categoría", placeholder="Ej: Tratamientos faciales")
            c1, c2, c3 = st.columns(3)
            n_mu = c1.number_input(
                "μ media (min)",
                min_value=0.1,
                step=1.0,
                value=None,
                placeholder="Ej: 45",
            )
            n_sigma = c2.number_input(
                "σ desv. est. (min)",
                min_value=0.0,
                step=0.5,
                value=None,
                placeholder="Sin definir",
            )
            n_rho = c3.number_input(
                "ρ alistamiento (min)",
                min_value=0.0,
                step=1.0,
                value=None,
                placeholder="Sin definir",
            )
            n_maq = st.checkbox("Requiere máquina láser (m = 1)", value=False)
            if st.form_submit_button("Crear procedimiento", type="primary"):
                try:
                    with get_connection(DEFAULT_DB_PATH) as conn:
                        crear_procedimiento(
                            conn,
                            nombre=n_nombre,
                            categoria=n_cat,
                            mu=n_mu,
                            sigma=n_sigma,
                            rho=n_rho,
                            requiere_maquina=n_maq,
                            activo=True,
                        )
                    st.success("Procedimiento creado correctamente.")
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc))


def _render_tab_cabinas() -> None:
    st.subheader("Cabinas y colaboradoras")
    st.caption(
        "El centro opera con 3 cabinas idénticas (una colaboradora por cabina, todas capacitadas para todos los procedimientos)."
    )

    with get_connection(DEFAULT_DB_PATH) as conn:
        cabinas = listar_cabinas(conn)

    with st.form("form_cabinas"):
        ediciones = []
        for cab in cabinas:
            c1, c2 = st.columns([1, 2])
            nombre = c1.text_input(
                f"Nombre cabina #{cab['id']}",
                value=cab["nombre"],
                key=f"cab_nombre_{cab['id']}",
            )
            colab = c2.text_input(
                f"Colaboradora asignada (cabina #{cab['id']})",
                value=cab["colaboradora"] or "",
                placeholder="Sin definir (opcional)",
                key=f"cab_colab_{cab['id']}",
            )
            ediciones.append((int(cab["id"]), nombre, colab))

        if st.form_submit_button("Guardar cabinas", type="primary"):
            try:
                with get_connection(DEFAULT_DB_PATH) as conn:
                    for cab_id, nombre, colab in ediciones:
                        actualizar_cabina(
                            conn, cab_id, nombre=nombre, colaboradora=colab
                        )
                st.success("Información de cabinas guardada.")
                st.rerun()
            except ValidationError as exc:
                st.error(str(exc))


def render() -> None:
    st.header("Configuración")

    with get_connection(DEFAULT_DB_PATH) as conn:
        params = obtener_parametros_actuales(conn)
        estado = evaluar_completitud(conn)
        jornadas_activas = hay_jornadas_abiertas_con_citas(conn)

    tab_comp, tab_glob, tab_buf, tab_proc, tab_cab = st.tabs(
        [
            "1. Estado de completitud",
            "2. Parámetros globales",
            "3. Bloques buffer (B)",
            "4. Procedimientos",
            "5. Cabinas y colaboradoras",
        ]
    )

    with tab_comp:
        _render_tab_completitud(estado, params, jornadas_activas)
    with tab_glob:
        _render_tab_parametros_globales(params, jornadas_activas)
    with tab_buf:
        _render_tab_buffers(params)
    with tab_proc:
        _render_tab_procedimientos(params)
    with tab_cab:
        _render_tab_cabinas()
