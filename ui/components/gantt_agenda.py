"""Diagrama Gantt interactivo de la agenda del día (Cabinas 1–3 + Máquina Láser)."""

from __future__ import annotations

from typing import Any

import plotly.graph_objects as go

from db.services.agenda import formatear_rango_hhmm, minutos_a_hhmm
from db.services.configuracion import minutos_desde_apertura


COLOR_LASER = "#1D4ED8"          # Azul intenso para procedimientos con máquina láser
COLOR_LASER_BORDE = "#1E3A8A"
COLOR_SIN_LASER = "#0F766E"      # Verde azulado para procedimientos sin máquina
COLOR_SIN_LASER_BORDE = "#115E59"
COLOR_MAQUINA = "#7C3AED"        # Violeta para la fila dedicada de Máquina Láser
COLOR_MAQUINA_BORDE = "#5B21B6"
COLOR_BUFFER = "rgba(245, 158, 11, 0.28)"
COLOR_BUFFER_BORDE = "#D97706"
COLOR_CANDIDATA = "rgba(234, 88, 12, 0.30)"
COLOR_CANDIDATA_BORDE = "#EA580C"


def _etiqueta_cabina(cabina: dict[str, Any]) -> str:
    colab = (cabina.get("colaboradora") or "").strip()
    if colab:
        return f"{cabina['nombre']}<br><sup>{colab}</sup>"
    return cabina["nombre"]


def _truncar(texto: str, max_len: int = 22) -> str:
    if len(texto) <= max_len:
        return texto
    return texto[: max_len - 1] + "…"


def construir_gantt_agenda(
    *,
    citas: list[dict[str, Any]],
    buffers: list[dict[str, Any]],
    cabinas: list[dict[str, Any]],
    apertura_str: str,
    duracion_T: int,
    fecha_col: str,
    candidata_preview: dict[str, Any] | None = None,
) -> go.Figure:
    """Construye la línea de tiempo Plotly con Cabina 1, Cabina 2, Cabina 3 y Máquina Láser.

    `candidata_preview` (opcional): diccionario con `s_n`, `c_n`, `delta_reservado`,
    `requiere_maquina`, `procedimiento_nombre`, `etiqueta` para superponer en la gráfica
    la franja recomendada/seleccionada antes de confirmar.
    """
    cabinas_por_id = {int(c["id"]): c for c in cabinas}
    fila_cabina = {
        cid: _etiqueta_cabina(cabinas_por_id.get(cid, {"id": cid, "nombre": f"Cabina {cid}"}))
        for cid in (1, 2, 3)
    }
    fila_maquina = "⚡ Máquina Láser<br><sup>Recurso único compartido</sup>"

    orden_filas = [
        fila_cabina[1],
        fila_cabina[2],
        fila_cabina[3],
        fila_maquina,
    ]
    indice_fila = {nombre: idx for idx, nombre in enumerate(orden_filas)}

    fig = go.Figure()

    # Trazas dummy solo para leyenda limpia y clara
    leyendas = [
        ("Cita con máquina láser (m=1)", COLOR_LASER, COLOR_LASER_BORDE),
        ("Cita sin máquina (m=0)", COLOR_SIN_LASER, COLOR_SIN_LASER_BORDE),
        ("Uso exclusivo Máquina Láser", COLOR_MAQUINA, COLOR_MAQUINA_BORDE),
        ("Bloque buffer fijo (B)", COLOR_BUFFER, COLOR_BUFFER_BORDE),
    ]
    if candidata_preview is not None:
        leyendas.append(("Previsualización franja candidata", COLOR_CANDIDATA, COLOR_CANDIDATA_BORDE))

    for nombre_ley, fill_c, line_c in leyendas:
        fig.add_trace(
            go.Bar(
                x=[0],
                y=[orden_filas[0]],
                orientation="h",
                name=nombre_ley,
                marker=dict(color=fill_c, line=dict(color=line_c, width=1.5)),
                hoverinfo="skip",
                visible="legendonly" if False else True,
                showlegend=True,
                width=0.001,
            )
        )

    # 1. Bloques buffer B en las 3 cabinas (y sombra suave en fila láser como referencia visual)
    for b in buffers:
        ini_b = minutos_desde_apertura(b["hora_inicio"], apertura_str)
        fin_b = minutos_desde_apertura(b["hora_fin"], apertura_str)
        dur_b = fin_b - ini_b
        if dur_b <= 0:
            continue
        rango_b = f"{b['hora_inicio']} – {b['hora_fin']}"
        hover_b = (
            f"<b>Bloque buffer: {b['etiqueta']}</b><br>"
            f"Horario: {rango_b} ({dur_b} min)<br>"
            f"No asignable por restricción 3"
        )
        for fila_nombre in orden_filas:
            fig.add_trace(
                go.Bar(
                    base=[ini_b],
                    x=[dur_b],
                    y=[fila_nombre],
                    orientation="h",
                    width=0.68,
                    marker=dict(
                        color=COLOR_BUFFER,
                        line=dict(color=COLOR_BUFFER_BORDE, width=1.2),
                        pattern=dict(shape="/", fgcolor="rgba(217, 119, 6, 0.35)"),
                    ),
                    text=[_truncar(b["etiqueta"], 18) if fila_nombre != fila_maquina else ""],
                    textposition="inside",
                    insidetextanchor="middle",
                    textfont=dict(color="#92400E", size=11),
                    hovertemplate=hover_b + "<extra></extra>",
                    showlegend=False,
                )
            )

    # 2. Citas confirmadas en cabinas + fila de máquina láser
    for cita in citas:
        if cita.get("estado") != "confirmada":
            continue
        s_n = int(cita["s_n"])
        delta_res = int(cita["delta_reservado"])
        fin_res = s_n + delta_res
        c_n = int(cita["c_n"])
        req_m = bool(cita["requiere_maquina"])
        rango = formatear_rango_hhmm(s_n, fin_res, apertura_str)
        proc_nom = cita["procedimiento_nombre"]
        cli_nom = cita["cliente_nombre"]
        origen = cita.get("origen", "")
        reg = cita.get("registro_decision") or {}
        regla = reg.get("regla_decisoria", origen)

        color_fill = COLOR_LASER if req_m else COLOR_SIN_LASER
        color_borde = COLOR_LASER_BORDE if req_m else COLOR_SIN_LASER_BORDE
        prefijo = "⚡ " if req_m else ""
        etiqueta_bloque = (
            f"{prefijo}{_truncar(proc_nom, 18)}<br>{_truncar(cli_nom, 16)}"
            if delta_res >= 25
            else f"{prefijo}{_truncar(proc_nom, 12)}"
        )

        hover_cita = (
            f"<b>{prefijo}{proc_nom}</b><br>"
            f"Cliente: {cli_nom}<br>"
            f"Cabina: Cabina {c_n}<br>"
            f"Horario reservado: {rango}<br>"
            f"Bloque Δ: {delta_res} min (exacto {float(cita['delta_exacto']):.2f} min)<br>"
            f"Origen: {origen} · Regla: {regla}"
        )

        fig.add_trace(
            go.Bar(
                base=[s_n],
                x=[delta_res],
                y=[fila_cabina[c_n]],
                orientation="h",
                width=0.66,
                marker=dict(color=color_fill, line=dict(color=color_borde, width=1.5)),
                text=[etiqueta_bloque],
                textposition="inside",
                insidetextanchor="middle",
                textfont=dict(color="white", size=11),
                hovertemplate=hover_cita + "<extra></extra>",
                showlegend=False,
            )
        )

        # Réplica en la fila exclusiva de Máquina Láser cuando m_i = 1
        if req_m:
            hover_maq = (
                f"<b>⚡ Máquina Láser — Cabina {c_n}</b><br>"
                f"Procedimiento: {proc_nom}<br>"
                f"Cliente: {cli_nom}<br>"
                f"Bloque reservado (incluye margen δ): {rango} ({delta_res} min)"
            )
            fig.add_trace(
                go.Bar(
                    base=[s_n],
                    x=[delta_res],
                    y=[fila_maquina],
                    orientation="h",
                    width=0.62,
                    marker=dict(color=COLOR_MAQUINA, line=dict(color=COLOR_MAQUINA_BORDE, width=1.5)),
                    text=[f"Cab. {c_n} · {_truncar(proc_nom, 14)}" if delta_res >= 20 else f"C{c_n}"],
                    textposition="inside",
                    insidetextanchor="middle",
                    textfont=dict(color="white", size=11),
                    hovertemplate=hover_maq + "<extra></extra>",
                    showlegend=False,
                )
            )

    # 3. Previsualización de candidata seleccionada/recomendada (antes de confirmar)
    if candidata_preview is not None:
        s_p = int(candidata_preview["s_n"])
        d_p = int(candidata_preview["delta_reservado"])
        c_p = int(candidata_preview["c_n"])
        req_p = bool(candidata_preview.get("requiere_maquina", False))
        etiq_p = candidata_preview.get("etiqueta", "Candidata")
        rango_p = formatear_rango_hhmm(s_p, s_p + d_p, apertura_str)
        hover_p = (
            f"<b>★ {etiq_p}</b><br>"
            f"Cabina {c_p} · {rango_p} ({d_p} min)<br>"
            f"Pendiente de confirmación"
        )
        filas_p = [fila_cabina[c_p]]
        if req_p:
            filas_p.append(fila_maquina)

        for fp in filas_p:
            fig.add_trace(
                go.Bar(
                    base=[s_p],
                    x=[d_p],
                    y=[fp],
                    orientation="h",
                    width=0.72,
                    marker=dict(
                        color=COLOR_CANDIDATA,
                        line=dict(color=COLOR_CANDIDATA_BORDE, width=2.5),
                    ),
                    text=[f"★ {etiq_p}"],
                    textposition="inside",
                    insidetextanchor="middle",
                    textfont=dict(color="#9A3412", size=11),
                    hovertemplate=hover_p + "<extra></extra>",
                    showlegend=False,
                )
            )

    # Línea separadora sutil entre Cabina 3 y la fila de Máquina Láser
    fig.add_hline(
        y=2.5,
        line_width=1.5,
        line_dash="dot",
        line_color="#64748B",
    )

    # Eje X con marcas horarias limpias (cada 60 min si T > 360, si no cada 30 min)
    paso_ticks = 60 if duracion_T > 360 else 30
    tick_vals = list(range(0, duracion_T + 1, paso_ticks))
    if tick_vals[-1] != duracion_T:
        tick_vals.append(duracion_T)
    tick_text = [minutos_a_hhmm(t, apertura_str) for t in tick_vals]

    fig.update_layout(
        title=dict(
            text=f"Línea de tiempo planeada — {fecha_col}",
            font=dict(size=16),
            x=0.0,
        ),
        barmode="overlay",
        height=390,
        margin=dict(l=20, r=20, t=55, b=45),
        xaxis=dict(
            title="Hora del día",
            range=[0, duracion_T],
            tickmode="array",
            tickvals=tick_vals,
            ticktext=tick_text,
            showgrid=True,
            gridcolor="rgba(148, 163, 184, 0.30)",
            zeroline=False,
        ),
        yaxis=dict(
            categoryorder="array",
            categoryarray=list(reversed(orden_filas)),
            showgrid=False,
        ),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1.0,
            font=dict(size=11),
        ),
        plot_bgcolor="rgba(248, 250, 252, 0.6)",
        hoverlabel=dict(bgcolor="white", font_size=12),
    )

    # Mantener referencia usada (evita advertencias de linters)
    _ = indice_fila
    return fig
