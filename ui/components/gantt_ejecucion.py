"""Diagrama Gantt comparativo: Agenda planeada vs. Ejecución real (Fase 4)."""

from __future__ import annotations

from typing import Any

import plotly.graph_objects as go

from db.services.agenda import formatear_rango_hhmm, minutos_a_hhmm
from db.services.configuracion import minutos_desde_apertura
from db.services.ejecucion import ETIQUETAS_ESTADO_FINAL, minutos_float_a_hhmm


COLOR_PLANEADO = "rgba(148, 163, 184, 0.32)"
COLOR_PLANEADO_BORDE = "#64748B"
COLOR_REAL_LASER = "#1D4ED8"
COLOR_REAL_LASER_BORDE = "#1E3A8A"
COLOR_REAL_SIN_LASER = "#0F766E"
COLOR_REAL_SIN_LASER_BORDE = "#115E59"
COLOR_REAL_MAQUINA = "#7C3AED"
COLOR_REAL_MAQUINA_BORDE = "#5B21B6"
COLOR_BUFFER = "rgba(245, 158, 11, 0.25)"
COLOR_BUFFER_BORDE = "#D97706"


def _etiqueta_cabina(cabina: dict[str, Any]) -> str:
    colab = (cabina.get("colaboradora") or "").strip()
    if colab:
        return f"{cabina['nombre']}<br><sup>{colab}</sup>"
    return cabina["nombre"]


def _truncar(texto: str, max_len: int = 20) -> str:
    if len(texto) <= max_len:
        return texto
    return texto[: max_len - 1] + "…"


def construir_gantt_ejecucion(
    *,
    citas: list[dict[str, Any]],
    buffers: list[dict[str, Any]],
    cabinas: list[dict[str, Any]],
    apertura_str: str,
    duracion_T: int,
    fecha_col: str,
) -> go.Figure:
    """Construye la comparación visual entre bloques planeados y tiempos reales ejecutados."""
    cabinas_por_id = {int(c["id"]): c for c in cabinas}
    fila_cabina = {
        cid: _etiqueta_cabina(cabinas_por_id.get(cid, {"id": cid, "nombre": f"Cabina {cid}"}))
        for cid in (1, 2, 3)
    }
    fila_maquina = "⚡ Máquina Láser<br><sup>Recurso único compartido</sup>"
    orden_filas = [fila_cabina[1], fila_cabina[2], fila_cabina[3], fila_maquina]

    fig = go.Figure()

    # Leyenda limpia
    leyendas = [
        ("Bloque planeado [s_n, s_n+Δ)", COLOR_PLANEADO, COLOR_PLANEADO_BORDE),
        ("Real atendida (con láser)", COLOR_REAL_LASER, COLOR_REAL_LASER_BORDE),
        ("Real atendida (sin láser)", COLOR_REAL_SIN_LASER, COLOR_REAL_SIN_LASER_BORDE),
        ("Uso real Máquina Láser", COLOR_REAL_MAQUINA, COLOR_REAL_MAQUINA_BORDE),
        ("Buffer fijo (B)", COLOR_BUFFER, COLOR_BUFFER_BORDE),
    ]
    for nombre_ley, fill_c, line_c in leyendas:
        fig.add_trace(
            go.Bar(
                x=[0],
                y=[orden_filas[0]],
                orientation="h",
                name=nombre_ley,
                marker=dict(color=fill_c, line=dict(color=line_c, width=1.5)),
                hoverinfo="skip",
                showlegend=True,
                width=0.001,
            )
        )

    # 1. Bloques buffer B
    for b in buffers:
        ini_b = minutos_desde_apertura(b["hora_inicio"], apertura_str)
        fin_b = minutos_desde_apertura(b["hora_fin"], apertura_str)
        dur_b = fin_b - ini_b
        if dur_b <= 0:
            continue
        hover_b = f"<b>Buffer: {b['etiqueta']}</b><br>{b['hora_inicio']} – {b['hora_fin']} ({dur_b} min)"
        for fn in orden_filas:
            fig.add_trace(
                go.Bar(
                    base=[ini_b],
                    x=[dur_b],
                    y=[fn],
                    orientation="h",
                    width=0.72,
                    marker=dict(
                        color=COLOR_BUFFER,
                        line=dict(color=COLOR_BUFFER_BORDE, width=1.0),
                        pattern=dict(shape="/", fgcolor="rgba(217, 119, 6, 0.30)"),
                    ),
                    text=[_truncar(b["etiqueta"], 16) if fn != fila_maquina else ""],
                    textposition="inside",
                    insidetextanchor="middle",
                    textfont=dict(color="#92400E", size=10),
                    hovertemplate=hover_b + "<extra></extra>",
                    showlegend=False,
                )
            )

    max_fin_visual = float(duracion_T)

    # 2. Bloques planeados (banda superior translúcida) y bloques reales (banda inferior sólida)
    llegadas_x: list[float] = []
    llegadas_y: list[str] = []
    llegadas_color: list[str] = []
    llegadas_hover: list[str] = []

    for c in citas:
        s_n = float(c["s_n"])
        d_res = float(c["delta_reservado"])
        c_n = int(c["c_n"])
        req_m = bool(c["requiere_maquina"])
        proc_nom = c["procedimiento_nombre"]
        cli_nom = c["cliente_nombre"]
        estado_f = c.get("estado_final")
        estado_lbl = ETIQUETAS_ESTADO_FINAL.get(estado_f, "Pendiente de registro")

        # Bloque planeado (offset vertical hacia arriba dentro de la fila)
        hover_plan = (
            f"<b>Planeado: {proc_nom}</b><br>"
            f"Cliente: {cli_nom} · Cabina {c_n}<br>"
            f"Horario planeado: {c['hora_planeada_inicio']} – {c['hora_planeada_fin']} ({int(d_res)} min)<br>"
            f"Estado ejecución: {estado_lbl}"
        )
        fig.add_trace(
            go.Bar(
                base=[s_n],
                x=[d_res],
                y=[fila_cabina[c_n]],
                offset=0.04,
                width=0.30,
                orientation="h",
                marker=dict(
                    color=COLOR_PLANEADO,
                    line=dict(color=COLOR_PLANEADO_BORDE, width=1.2),
                ),
                hovertemplate=hover_plan + "<extra></extra>",
                showlegend=False,
            )
        )

        # Marcador de llegada real a_n
        if c.get("llegada_real") is not None:
            a_n = float(c["llegada_real"])
            retraso = float(c.get("retraso_llegada_min") or 0.0)
            excede = bool(c.get("excede_tolerancia", False))
            llegadas_x.append(a_n)
            llegadas_y.append(fila_cabina[c_n])
            llegadas_color.append("#DC2626" if excede else "#0284C7")
            llegadas_hover.append(
                f"<b>Llegada real (a_n): {c['llegada_real_hhmm']}</b><br>"
                f"Cliente: {cli_nom} · {proc_nom}<br>"
                f"Desviación vs. s_n: {retraso:+.0f} min"
                + (" (EXCEDE tolerancia τ)" if excede else "")
            )

        # Bloque real ejecutado si fue atendida
        if estado_f == "atendida" and c.get("inicio_real") is not None and c.get("fin_real") is not None:
            i_n = float(c["inicio_real"])
            f_n = float(c["fin_real"])
            dur_r = f_n - i_n
            max_fin_visual = max(max_fin_visual, f_n)

            fill_r = COLOR_REAL_LASER if req_m else COLOR_REAL_SIN_LASER
            line_r = COLOR_REAL_LASER_BORDE if req_m else COLOR_REAL_SIN_LASER_BORDE
            espera = float(c.get("espera_min") or 0.0)
            rango_r = f"{c['inicio_real_hhmm']} – {c['fin_real_hhmm']}"

            hover_real = (
                f"<b>Real ejecutado: {proc_nom}</b><br>"
                f"Cliente: {cli_nom} · Cabina {c_n}<br>"
                f"Llegada a_n: {c['llegada_real_hhmm']} · Espera: {espera:.0f} min<br>"
                f"Atención [I_n, F_n): {rango_r} ({dur_r:.0f} min)"
            )
            fig.add_trace(
                go.Bar(
                    base=[i_n],
                    x=[dur_r],
                    y=[fila_cabina[c_n]],
                    offset=-0.34,
                    width=0.34,
                    orientation="h",
                    marker=dict(color=fill_r, line=dict(color=line_r, width=1.4)),
                    text=[_truncar(cli_nom, 16) if dur_r >= 20 else ""],
                    textposition="inside",
                    insidetextanchor="middle",
                    textfont=dict(color="white", size=10),
                    hovertemplate=hover_real + "<extra></extra>",
                    showlegend=False,
                )
            )

            if req_m:
                fig.add_trace(
                    go.Bar(
                        base=[i_n],
                        x=[dur_r],
                        y=[fila_maquina],
                        offset=-0.28,
                        width=0.52,
                        orientation="h",
                        marker=dict(
                            color=COLOR_REAL_MAQUINA,
                            line=dict(color=COLOR_REAL_MAQUINA_BORDE, width=1.4),
                        ),
                        text=[f"C{c_n}"],
                        textposition="inside",
                        insidetextanchor="middle",
                        textfont=dict(color="white", size=10),
                        hovertemplate=hover_real + "<extra></extra>",
                        showlegend=False,
                    )
                )

    if llegadas_x:
        fig.add_trace(
            go.Scatter(
                x=llegadas_x,
                y=llegadas_y,
                mode="markers",
                name="Llegada real cliente (a_n)",
                marker=dict(
                    symbol="diamond",
                    size=10,
                    color=llegadas_color,
                    line=dict(color="white", width=1.2),
                ),
                hovertemplate="%{text}<extra></extra>",
                text=llegadas_hover,
                showlegend=True,
            )
        )

    # Línea de cierre oficial T
    cierre_hhmm = minutos_a_hhmm(duracion_T, apertura_str)
    fig.add_vline(
        x=duracion_T,
        line_width=2,
        line_dash="dash",
        line_color="#DC2626",
        annotation_text=f"Cierre T ({cierre_hhmm})",
        annotation_position="top left",
        annotation_font=dict(color="#DC2626", size=11),
    )
    fig.add_hline(y=2.5, line_width=1.4, line_dash="dot", line_color="#64748B")

    x_max = int(max_fin_visual) + (15 if max_fin_visual > duracion_T else 0)
    paso_ticks = 60 if x_max > 360 else 30
    tick_vals = list(range(0, x_max + 1, paso_ticks))
    if duracion_T not in tick_vals:
        tick_vals.append(duracion_T)
        tick_vals.sort()
    tick_text = [minutos_float_a_hhmm(t, apertura_str) or "" for t in tick_vals]

    fig.update_layout(
        title=dict(
            text=f"Comparativo Planeado vs. Real ejecutado — {fecha_col}",
            font=dict(size=16),
            x=0.0,
        ),
        barmode="overlay",
        height=420,
        margin=dict(l=20, r=20, t=60, b=45),
        xaxis=dict(
            title="Hora del día",
            range=[0, x_max],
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
        plot_bgcolor="rgba(248, 250, 252, 0.65)",
        hoverlabel=dict(bgcolor="white", font_size=12),
    )
    return fig
