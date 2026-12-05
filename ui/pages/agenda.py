"""Vista de Agenda del día (Fase 3).

Incluye:
- Bloqueo por completitud de parámetros del modelo.
- Selector de fecha, estado de jornada y métricas de ocupación planeada.
- Diagrama Gantt interactivo por cabinas (1–3) + fila exclusiva de Máquina Láser + buffers.
- Flujo completo 'Agendar cita' con heurística constructiva, desglose explicable,
  alternativas, sugerencia de próximos días cuando no hay cupo y override manual validado.
- Detalle de citas confirmadas/canceladas, trazabilidad de decisión y cancelación lógica.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd
import streamlit as st

from db.database import TZ_BOGOTA
from db.services.agenda import (
    AgendaError,
    EvaluacionSolicitud,
    cancelar_cita,
    confirmar_cita,
    create_cliente,
    evaluar_solicitud_cita,
    formatear_fecha_col,
    formatear_rango_hhmm,
    list_citas_jornada,
    list_clientes,
    minutos_a_hhmm,
    obtener_contexto_jornada,
    resumen_agenda_dia,
    validar_asignacion_manual,
)
from db.services.configuracion import calcular_delta_preview, list_procedimientos
from ui.components.banner_completitud import render_banner_bloqueo
from ui.components.gantt_agenda import construir_gantt_agenda


ESTADO_BADGE = {
    "abierta": "🟢 Abierta",
    "en_ejecucion": "🟡 En ejecución",
    "cerrada": "🔒 Cerrada",
}


def _hoy_bogota() -> date:
    return datetime.now(TZ_BOGOTA).date()


def _limpiar_evaluacion_sesion() -> None:
    st.session_state.pop("agenda_eval_actual", None)
    st.session_state.pop("agenda_preview_candidata", None)


def _cambiar_fecha(nueva_fecha: date) -> None:
    st.session_state["agenda_fecha_sel"] = nueva_fecha
    _limpiar_evaluacion_sesion()


def _generar_horas_horario(apertura: str, duracion_T: int, paso: int) -> list[str]:
    horas: list[str] = []
    t = 0
    while t <= duracion_T:
        horas.append(minutos_a_hhmm(t, apertura))
        t += paso
    if horas and horas[-1] != minutos_a_hhmm(duracion_T, apertura):
        horas.append(minutos_a_hhmm(duracion_T, apertura))
    return horas


def _render_cabecera_y_kpis(fecha_sel: date, contexto: dict[str, Any]) -> None:
    col_nav1, col_nav2, col_nav3, col_nav4, col_estado = st.columns([1.2, 2.0, 1.0, 1.2, 2.6])
    with col_nav1:
        st.button(
            "◀ Anterior",
            use_container_width=True,
            on_click=_cambiar_fecha,
            args=(fecha_sel - timedelta(days=1),),
        )
    with col_nav2:
        nueva_f = st.date_input(
            "Fecha de agenda",
            value=fecha_sel,
            format="DD/MM/YYYY",
            label_visibility="collapsed",
            key="agenda_date_input_widget",
        )
        if nueva_f != fecha_sel:
            _cambiar_fecha(nueva_f)
            st.rerun()
    with col_nav3:
        st.button(
            "Hoy",
            use_container_width=True,
            on_click=_cambiar_fecha,
            args=(_hoy_bogota(),),
        )
    with col_nav4:
        st.button(
            "Siguiente ▶",
            use_container_width=True,
            on_click=_cambiar_fecha,
            args=(fecha_sel + timedelta(days=1),),
        )
    with col_estado:
        estado_txt = ESTADO_BADGE.get(contexto["estado_jornada"], contexto["estado_jornada"])
        version_cfg = contexto["parametros"]["version"]
        snap_txt = " (snapshot congelado)" if contexto["usa_snapshot_congelado"] else " (config. activa)"
        st.markdown(
            f"**{contexto['fecha_col']}** · {estado_txt} · "
            f"Horario `{contexto['parametros']['apertura']}–{contexto['parametros']['cierre']}` · "
            f"Params v{version_cfg}{snap_txt}"
        )

    resumen = resumen_agenda_dia(contexto["fecha"])
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Citas confirmadas", resumen["total_citas"])
    c2.metric("Citas con láser ⚡", resumen["citas_laser"])
    c3.metric("Ocupación cabinas", f"{resumen['pct_ocupacion_cabinas']:.1f}%")
    c4.metric("Uso máquina láser", f"{resumen['pct_ocupacion_laser']:.1f}%")
    cargas = resumen["carga_cabinas"]
    c5.metric(
        "Carga C1 / C2 / C3 (min)",
        f"{cargas[1]} / {cargas[2]} / {cargas[3]}",
    )


def _render_selector_cliente() -> int | None:
    clientes = list_clientes()
    modo_cliente = st.radio(
        "Cliente",
        options=["Seleccionar existente", "Nuevo cliente"],
        horizontal=True,
        key="agenda_modo_cliente",
    )

    if modo_cliente == "Seleccionar existente":
        if not clientes:
            st.info("Aún no hay clientes registrados. Cambia a 'Nuevo cliente' para crear el primero.")
            return None
        etiquetas = {
            c["id"]: f"{c['nombre']}" + (f" · {c['telefono']}" if c.get("telefono") else "")
            for c in clientes
        }
        return st.selectbox(
            "Buscar / elegir cliente",
            options=[c["id"] for c in clientes],
            format_func=lambda cid: etiquetas[cid],
            key="agenda_cliente_existente_id",
        )

    col_n, col_t, col_b = st.columns([2.2, 1.5, 1.0])
    with col_n:
        nuevo_nombre = st.text_input(
            "Nombre completo *",
            placeholder="Ej. María Gómez",
            key="agenda_nuevo_cliente_nombre",
        )
    with col_t:
        nuevo_tel = st.text_input(
            "Teléfono (opcional)",
            placeholder="Ej. 3101234567",
            key="agenda_nuevo_cliente_tel",
        )
    with col_b:
        st.write("")
        st.write("")
        if st.button("Registrar cliente", use_container_width=True, key="btn_crear_cliente_inline"):
            try:
                creado = create_cliente(nuevo_nombre, nuevo_tel)
                st.session_state["agenda_ultimo_cliente_creado"] = creado["id"]
                st.success(f"Cliente '{creado['nombre']}' registrado (ID {creado['id']}).")
                st.rerun()
            except AgendaError as exc:
                st.error(str(exc))

    ultimo_id = st.session_state.get("agenda_ultimo_cliente_creado")
    if ultimo_id:
        match = next((c for c in clientes if c["id"] == ultimo_id), None)
        if match:
            st.caption(f"Cliente listo para agendar: **{match['nombre']}**")
            return int(match["id"])
    return None


def _render_flujo_agendar(contexto: dict[str, Any]) -> None:
    if contexto["estado_jornada"] == "cerrada":
        st.warning("Esta jornada se encuentra cerrada y no admite nuevas citas.")
        return

    params = contexto["parametros"]
    apertura = params["apertura"]
    cierre = params["cierre"]
    duracion_T = contexto["duracion_T"]
    grilla_g = int(params["grilla_g"])

    st.subheader("Nueva solicitud de cita")

    # 1. Cliente
    cliente_id = _render_selector_cliente()

    # 2. Procedimiento
    procs_activos = list_procedimientos(solo_activos=True)
    procs_agendables = [
        p
        for p in procs_activos
        if p["sigma"] is not None
        and p["rho"] is not None
        and (not p["requiere_maquina"] or params.get("delta") is not None)
    ]
    procs_incompletos = [p for p in procs_activos if p not in procs_agendables]

    if not procs_agendables:
        st.error(
            "No hay procedimientos activos con parámetros completos (σ, ρ y δ si requiere láser). "
            "Ve a Configuración para completarlos."
        )
        return

    if procs_incompletos:
        st.caption(
            "Procedimientos omitidos por parámetros incompletos: "
            + ", ".join(p["nombre"] for p in procs_incompletos)
        )

    proc_por_id = {int(p["id"]): p for p in procs_agendables}
    col_p1, col_p2 = st.columns([2.4, 2.0])
    with col_p1:
        proc_id = st.selectbox(
            "Procedimiento",
            options=list(proc_por_id.keys()),
            format_func=lambda pid: (
                f"{'⚡ ' if proc_por_id[pid]['requiere_maquina'] else ''}"
                f"{proc_por_id[pid]['nombre']} ({proc_por_id[pid]['categoria']})"
            ),
            key="agenda_proc_sel",
        )
    proc_sel = proc_por_id[int(proc_id)]

    # Desglose previo del bloque Δ_i
    preview_delta = calcular_delta_preview(
        mu=proc_sel["mu"],
        sigma=proc_sel["sigma"],
        rho=proc_sel["rho"],
        requiere_maquina=proc_sel["requiere_maquina"],
        k=params["k"],
        delta=params["delta"],
    )
    with col_p2:
        etiqueta_maq = "⚡ Requiere máquina láser (m=1)" if proc_sel["requiere_maquina"] else "Sin máquina láser (m=0)"
        st.info(
            f"**Bloque reservado Δ = {preview_delta.delta_reservado} min** · {etiqueta_maq}\n\n"
            f"`{preview_delta.desglose}`"
        )

    # 3. Ventana horaria preferida opcional
    usar_ventana = st.checkbox(
        "Restringir búsqueda a una ventana horaria preferida (opcional)",
        value=False,
        key="agenda_usar_ventana",
    )
    ventana_ini_hhmm: str | None = None
    ventana_fin_hhmm: str | None = None
    if usar_ventana:
        opciones_horas = _generar_horas_horario(apertura, duracion_T, max(grilla_g, 15))
        cv1, cv2 = st.columns(2)
        with cv1:
            ventana_ini_hhmm = st.selectbox(
                "Desde",
                options=opciones_horas[:-1],
                index=0,
                key="agenda_ventana_ini",
            )
        with cv2:
            idx_ini = opciones_horas.index(ventana_ini_hhmm)
            opciones_fin = opciones_horas[idx_ini + 1 :]
            ventana_fin_hhmm = st.selectbox(
                "Hasta",
                options=opciones_fin,
                index=len(opciones_fin) - 1,
                key="agenda_ventana_fin",
            )

    # 4. Botón principal de evaluación heurística
    if st.button(
        "🔎 Buscar disponibilidad (Heurística Best-Fit + Least-Loaded)",
        type="primary",
        use_container_width=True,
        key="btn_buscar_disponibilidad",
    ):
        try:
            evaluacion = evaluar_solicitud_cita(
                fecha_iso=contexto["fecha"],
                procedimiento_id=int(proc_id),
                ventana_inicio_hhmm=ventana_ini_hhmm,
                ventana_fin_hhmm=ventana_fin_hhmm,
                num_alternativas=3,
            )
            st.session_state["agenda_eval_actual"] = evaluacion
            if evaluacion.resultado_motor.disponible and evaluacion.resultado_motor.recomendada:
                rec = evaluacion.resultado_motor.recomendada
                st.session_state["agenda_preview_candidata"] = {
                    "s_n": rec.s_n,
                    "c_n": rec.c_n,
                    "delta_reservado": rec.delta_reservado,
                    "requiere_maquina": evaluacion.procedimiento.requiere_maquina,
                    "procedimiento_nombre": evaluacion.procedimiento.nombre,
                    "etiqueta": "Recomendada",
                }
            else:
                st.session_state.pop("agenda_preview_candidata", None)
            st.rerun()
        except AgendaError as exc:
            st.error(str(exc))

    # 5. Resultados de la evaluación si corresponden a la fecha y procedimiento actuales
    evaluacion: EvaluacionSolicitud | None = st.session_state.get("agenda_eval_actual")
    if evaluacion is not None and (
        evaluacion.fecha != contexto["fecha"]
        or int(evaluacion.procedimiento.id) != int(proc_id)
    ):
        evaluacion = None

    if evaluacion is not None:
        _render_resultados_evaluacion(evaluacion, cliente_id, contexto)

    # 6. Agendamiento manual (Override validado)
    st.divider()
    _render_override_manual(contexto, proc_sel, cliente_id)


def _render_resultados_evaluacion(
    evaluacion: EvaluacionSolicitud,
    cliente_id: int | None,
    contexto: dict[str, Any],
) -> None:
    res = evaluacion.resultado_motor
    reg = res.registro_decision
    cabinas_por_id = {int(c["id"]): c for c in contexto["cabinas"]}

    def _nombre_cab(cid: int) -> str:
        c = cabinas_por_id.get(cid, {})
        colab = (c.get("colaboradora") or "").strip()
        return f"Cabina {cid} ({colab})" if colab else f"Cabina {cid}"

    if not res.disponible or res.recomendada is None:
        st.error(
            f"**Sin disponibilidad el {evaluacion.fecha_col}** para '{evaluacion.procedimiento.nombre}' "
            f"(bloque requerido Δ = {res.bloque.delta_reservado} min)."
        )
        if evaluacion.sugerencias_proximos_dias:
            st.markdown("#### Próximos días con disponibilidad")
            for idx, sug in enumerate(evaluacion.sugerencias_proximos_dias):
                sc1, sc2, sc3 = st.columns([2.2, 2.5, 1.3])
                sc1.markdown(f"**{sug['fecha_col']}** ({sug['total_franjas_factibles']} franjas)")
                sc2.markdown(
                    f"Mejor opción: **{sug['rango_horario']}** en {_nombre_cab(sug['c_n'])} "
                    f"(sobrante {sug['sobrante']} min)"
                )
                if sc3.button(
                    "Ir a este día",
                    key=f"btn_ir_sug_{idx}_{sug['fecha']}",
                    use_container_width=True,
                ):
                    _cambiar_fecha(date.fromisoformat(sug["fecha"]))
                    st.rerun()
        else:
            st.info(
                "No se encontraron huecos en los próximos 14 días bajo la ventana horaria actual. "
                "Prueba quitando la restricción de ventana horaria."
            )
        return

    rec = res.recomendada
    rango_rec = formatear_rango_hhmm(rec.s_n, rec.fin_reservado, evaluacion.apertura)

    st.success(
        f"### ★ Franja recomendada: {rango_rec} · {_nombre_cab(rec.c_n)}\n"
        f"**Bloque reservado Δ:** {rec.delta_reservado} min (exacto {res.bloque.delta_exacto:.2f} min) · "
        f"**Sobrante Best-Fit:** {rec.sobrante} min · "
        f"**Carga previa de cabina:** {rec.carga_cabina} min"
    )

    col_conf_rec, col_prev_rec = st.columns([2.0, 1.2])
    with col_conf_rec:
        if st.button(
            "✅ Confirmar franja recomendada",
            type="primary",
            disabled=cliente_id is None,
            use_container_width=True,
            key="btn_confirmar_recomendada",
        ):
            try:
                creada = confirmar_cita(
                    fecha_iso=evaluacion.fecha,
                    cliente_id=int(cliente_id),
                    procedimiento_id=int(evaluacion.procedimiento.id),
                    s_n=rec.s_n,
                    c_n=rec.c_n,
                    origen="recomendada",
                    registro_decision=reg.a_dict(),
                )
                _limpiar_evaluacion_sesion()
                st.toast(
                    f"Cita confirmada: {creada['rango_horario']} en Cabina {creada['c_n']}.",
                    icon="✅",
                )
                st.rerun()
            except AgendaError as exc:
                st.error(str(exc))
    with col_prev_rec:
        if cliente_id is None:
            st.caption("Selecciona o registra un cliente arriba para habilitar la confirmación.")

    # Desglose explicable de la decisión
    with st.expander("🔍 ¿Por qué la heurística eligió esta franja? (Trazabilidad)", expanded=True):
        st.markdown(
            f"- **Cálculo de bloque Δ:** `{res.bloque.desglose_texto}`\n"
            f"- **Franjas factibles evaluadas:** `{reg.total_franjas_factibles}` "
            f"(respetando cabinas, máquina láser y buffers)\n"
            f"- **Regla decisoria aplicada:** `{reg.regla_decisoria}`\n"
            f"- **Explicación:** {reg.explicacion}\n"
            f"- **Hueco físico utilizado:** "
            f"`{formatear_rango_hhmm(rec.hueco_inicio, rec.hueco_fin, evaluacion.apertura)}` "
            f"({rec.hueco_fin - rec.hueco_inicio} min totales → sobrante {rec.sobrante} min)"
        )

    # Alternativas (hasta 3 con horas de inicio distintas)
    if res.alternativas:
        st.markdown("#### Alternativas factibles (horas de inicio distintas)")
        cols_alt = st.columns(len(res.alternativas))
        for idx, alt in enumerate(res.alternativas):
            rango_alt = formatear_rango_hhmm(alt.s_n, alt.fin_reservado, evaluacion.apertura)
            with cols_alt[idx]:
                with st.container(border=True):
                    st.markdown(f"**Opción {idx + 1}: {rango_alt}**")
                    st.caption(
                        f"{_nombre_cab(alt.c_n)}\n\n"
                        f"Sobrante: {alt.sobrante} min · Carga cabina: {alt.carga_cabina} min"
                    )
                    if st.button(
                        "👁 Ver en Gantt",
                        use_container_width=True,
                        key=f"btn_prev_alt_{idx}_{alt.s_n}_{alt.c_n}",
                    ):
                        st.session_state["agenda_preview_candidata"] = {
                            "s_n": alt.s_n,
                            "c_n": alt.c_n,
                            "delta_reservado": alt.delta_reservado,
                            "requiere_maquina": evaluacion.procedimiento.requiere_maquina,
                            "procedimiento_nombre": evaluacion.procedimiento.nombre,
                            "etiqueta": f"Alternativa {idx + 1}",
                        }
                        st.rerun()
                    if st.button(
                        "Confirmar alternativa",
                        disabled=cliente_id is None,
                        use_container_width=True,
                        key=f"btn_conf_alt_{idx}_{alt.s_n}_{alt.c_n}",
                    ):
                        reg_alt = reg.a_dict()
                        reg_alt["regla_decisoria"] = f"Alternativa #{idx + 1} seleccionada"
                        reg_alt["sobrante_elegida"] = alt.sobrante
                        reg_alt["carga_cabina_elegida"] = alt.carga_cabina
                        reg_alt["explicacion"] = (
                            f"El usuario seleccionó la alternativa #{idx + 1} ({rango_alt} en Cabina {alt.c_n}, "
                            f"sobrante {alt.sobrante} min, carga {alt.carga_cabina} min) en lugar de la recomendada."
                        )
                        try:
                            creada = confirmar_cita(
                                fecha_iso=evaluacion.fecha,
                                cliente_id=int(cliente_id),
                                procedimiento_id=int(evaluacion.procedimiento.id),
                                s_n=alt.s_n,
                                c_n=alt.c_n,
                                origen="alternativa",
                                registro_decision=reg_alt,
                            )
                            _limpiar_evaluacion_sesion()
                            st.toast(
                                f"Cita alternativa confirmada: {creada['rango_horario']} en Cabina {creada['c_n']}.",
                                icon="✅",
                            )
                            st.rerun()
                        except AgendaError as exc:
                            st.error(str(exc))


def _render_override_manual(
    contexto: dict[str, Any],
    proc_sel: dict[str, Any],
    cliente_id: int | None,
) -> None:
    params = contexto["parametros"]
    apertura = params["apertura"]
    duracion_T = contexto["duracion_T"]
    grilla_g = int(params["grilla_g"])
    cabinas_por_id = {int(c["id"]): c for c in contexto["cabinas"]}

    with st.expander("🛠️ Asignación manual (Override validado contra restricciones 1–5)", expanded=False):
        st.caption(
            "Permite elegir manualmente cabina y hora de inicio para una solicitud puntual. "
            "El sistema valida estrictamente las restricciones 1–5 (sin solapamiento en cabina, "
            "exclusividad de máquina láser, respeto de buffers y límites de jornada) y mantiene "
            "el tamaño de bloque Δ calculado por el modelo."
        )
        cm1, cm2, cm3 = st.columns([1.2, 1.4, 2.4])
        with cm1:
            cab_manual = st.selectbox(
                "Cabina",
                options=[1, 2, 3],
                format_func=lambda cid: (
                    f"Cabina {cid}"
                    + (
                        f" ({cabinas_por_id[cid]['colaboradora']})"
                        if cabinas_por_id.get(cid, {}).get("colaboradora")
                        else ""
                    )
                ),
                key="agenda_manual_cabina",
            )
        with cm2:
            horas_posibles = _generar_horas_horario(apertura, duracion_T, grilla_g)
            hora_manual = st.selectbox(
                f"Hora de inicio (grilla cada {grilla_g} min)",
                options=horas_posibles[:-1] if len(horas_posibles) > 1 else horas_posibles,
                key="agenda_manual_hora",
            )
        with cm3:
            justificacion = st.text_input(
                "Justificación del override (opcional)",
                placeholder="Ej. Solicitud expresa de la cliente con colaboradora específica",
                key="agenda_manual_justif",
            )

        try:
            fact, bloque, s_n_manual = validar_asignacion_manual(
                fecha_iso=contexto["fecha"],
                procedimiento_id=int(proc_sel["id"]),
                hora_inicio_hhmm=hora_manual,
                cabina_id=int(cab_manual),
            )
            rango_m = formatear_rango_hhmm(
                s_n_manual,
                min(s_n_manual + bloque.delta_reservado, duracion_T + 1440),
                apertura,
            )
            if fact.factible:
                st.success(
                    f"Franja manual **factible** ({rango_m}, Cabina {cab_manual}, Δ = {bloque.delta_reservado} min). "
                    "Cumple todas las restricciones 1–5."
                )
            else:
                st.error(
                    "**Franja manual NO factible — Violaciones detectadas:**\n\n"
                    + "\n".join(f"- {v}" for v in fact.violaciones)
                )

            bm1, bm2 = st.columns([1.5, 2.0])
            with bm1:
                if st.button(
                    "👁 Previsualizar en Gantt",
                    disabled=not fact.factible,
                    use_container_width=True,
                    key="btn_prev_manual",
                ):
                    st.session_state["agenda_preview_candidata"] = {
                        "s_n": s_n_manual,
                        "c_n": int(cab_manual),
                        "delta_reservado": bloque.delta_reservado,
                        "requiere_maquina": bool(proc_sel["requiere_maquina"]),
                        "procedimiento_nombre": proc_sel["nombre"],
                        "etiqueta": "Manual",
                    }
                    st.rerun()
            with bm2:
                if st.button(
                    "Confirmar asignación manual (override)",
                    disabled=(not fact.factible) or (cliente_id is None),
                    use_container_width=True,
                    key="btn_confirmar_manual",
                ):
                    try:
                        creada = confirmar_cita(
                            fecha_iso=contexto["fecha"],
                            cliente_id=int(cliente_id),
                            procedimiento_id=int(proc_sel["id"]),
                            s_n=s_n_manual,
                            c_n=int(cab_manual),
                            origen="manual",
                            justificacion_manual=justificacion,
                        )
                        _limpiar_evaluacion_sesion()
                        st.toast(
                            f"Cita manual confirmada: {creada['rango_horario']} en Cabina {creada['c_n']}.",
                            icon="✅",
                        )
                        st.rerun()
                    except AgendaError as exc:
                        st.error(str(exc))
        except AgendaError as exc:
            st.error(str(exc))


def _render_listado_citas(contexto: dict[str, Any]) -> None:
    mostrar_canceladas = st.checkbox(
        "Mostrar también citas canceladas",
        value=False,
        key="agenda_mostrar_canceladas",
    )
    citas = list_citas_jornada(
        contexto["fecha"],
        incluir_canceladas=mostrar_canceladas,
    )

    if not citas:
        st.info(f"No hay citas registradas para el {contexto['fecha_col']}.")
        return

    filas = []
    for c in citas:
        reg = c.get("registro_decision") or {}
        filas.append(
            {
                "ID": c["id"],
                "Horario": c["rango_horario"],
                "Cabina": f"Cabina {c['c_n']}"
                + (f" ({c['cabina_colaboradora']})" if c.get("cabina_colaboradora") else ""),
                "Procedimiento": c["procedimiento_nombre"],
                "Láser": "⚡ Sí" if c["requiere_maquina"] else "No",
                "Cliente": c["cliente_nombre"],
                "Δ (min)": c["delta_reservado"],
                "Origen": c["origen"],
                "Regla": reg.get("regla_decisoria", "—"),
                "Estado": c["estado"],
            }
        )
    st.dataframe(pd.DataFrame(filas), use_container_width=True, hide_index=True)

    st.markdown("#### Inspeccionar decisión o cancelar cita")
    citas_por_id = {int(c["id"]): c for c in citas}
    cita_sel_id = st.selectbox(
        "Seleccionar cita",
        options=list(citas_por_id.keys()),
        format_func=lambda cid: (
            f"#{cid} · {citas_por_id[cid]['rango_horario']} · "
            f"Cabina {citas_por_id[cid]['c_n']} · {citas_por_id[cid]['procedimiento_nombre']} · "
            f"{citas_por_id[cid]['cliente_nombre']} [{citas_por_id[cid]['estado']}]"
        ),
        key="agenda_cita_inspeccion_id",
    )
    cita_sel = citas_por_id[int(cita_sel_id)]
    reg_sel = cita_sel.get("registro_decision") or {}
    bloque_reg = reg_sel.get("bloque") or {}

    col_d1, col_d2 = st.columns([2.2, 1.5])
    with col_d1:
        st.markdown(
            f"**Detalle de trazabilidad (Cita #{cita_sel['id']})**\n"
            f"- **Bloque Δ:** `{bloque_reg.get('desglose_texto', str(cita_sel['delta_reservado']) + ' min')}`\n"
            f"- **Origen:** `{cita_sel['origen']}` · **Regla:** `{reg_sel.get('regla_decisoria', '—')}`\n"
            f"- **Explicación:** {reg_sel.get('explicacion', 'Sin explicación registrada.')}"
        )
        if reg_sel.get("justificacion_manual"):
            st.caption(f"Justificación manual: {reg_sel['justificacion_manual']}")
        if reg_sel.get("motivo_cancelacion"):
            st.caption(f"Motivo de cancelación: {reg_sel['motivo_cancelacion']}")

    with col_d2:
        if cita_sel["estado"] == "confirmada" and contexto["estado_jornada"] != "cerrada":
            motivo = st.text_input(
                "Motivo de cancelación (opcional)",
                placeholder="Ej. Reprogramación solicitada por el cliente",
                key=f"motivo_cancel_{cita_sel['id']}",
            )
            if st.button(
                "🗑️ Cancelar cita (libera cabina y láser)",
                use_container_width=True,
                key=f"btn_cancelar_{cita_sel['id']}",
            ):
                try:
                    cancelar_cita(int(cita_sel["id"]), motivo=motivo)
                    _limpiar_evaluacion_sesion()
                    st.toast(f"Cita #{cita_sel['id']} cancelada correctamente.", icon="🗑️")
                    st.rerun()
                except AgendaError as exc:
                    st.error(str(exc))
        elif cita_sel["estado"] == "cancelada":
            st.info("Esta cita ya está cancelada (conservada en historial).")


def render() -> None:
    st.title("Agenda del día")
    if not render_banner_bloqueo("agendar"):
        return

    if "agenda_fecha_sel" not in st.session_state:
        st.session_state["agenda_fecha_sel"] = _hoy_bogota()

    fecha_sel: date = st.session_state["agenda_fecha_sel"]
    fecha_iso = fecha_sel.isoformat()
    contexto = obtener_contexto_jornada(fecha_iso)

    _render_cabecera_y_kpis(fecha_sel, contexto)

    # Diagrama Gantt interactivo (Cabinas 1–3 + Máquina Láser + Buffers + Previsualización)
    citas_confirmadas = list_citas_jornada(fecha_iso, incluir_canceladas=False)
    preview = st.session_state.get("agenda_preview_candidata")
    eval_sesion: EvaluacionSolicitud | None = st.session_state.get("agenda_eval_actual")
    if eval_sesion is not None and eval_sesion.fecha != fecha_iso:
        preview = None

    fig = construir_gantt_agenda(
        citas=citas_confirmadas,
        buffers=contexto["buffers"],
        cabinas=contexto["cabinas"],
        apertura_str=contexto["parametros"]["apertura"],
        duracion_T=contexto["duracion_T"],
        fecha_col=contexto["fecha_col"],
        candidata_preview=preview,
    )
    st.plotly_chart(fig, use_container_width=True)

    tab_agendar, tab_citas = st.tabs(
        ["➕ Agendar cita", f"📋 Citas del día ({len(citas_confirmadas)})"]
    )
    with tab_agendar:
        _render_flujo_agendar(contexto)
    with tab_citas:
        _render_listado_citas(contexto)
