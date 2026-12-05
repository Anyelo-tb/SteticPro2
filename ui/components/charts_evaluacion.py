"""Gráficos analíticos Plotly para la vista de Evaluación (Fase 5)."""

from __future__ import annotations

from typing import Any

import plotly.graph_objects as go


def construir_grafico_composicion_z(
    detalle: dict[str, Any],
    promedios_historicos: dict[str, Any] | None = None,
) -> go.Figure:
    """Muestra la descomposición ponderada w₁·Z₁, w₂·Z₂ y w₃·Z₃ de Z."""
    ev = detalle["evaluacion"]
    desc = detalle["descomposicion"]
    fecha_col = detalle["fecha_col"]

    categorias = [f"Jornada {fecha_col}"]
    y_z1 = [desc["aporte_z1"]]
    y_z2 = [desc["aporte_z2"]]
    y_z3 = [desc["aporte_z3"]]
    totales = [ev["z_total"]]

    if promedios_historicos and int(promedios_historicos.get("total_jornadas", 0)) > 1:
        categorias.append(f"Promedio histórico ({promedios_historicos['total_jornadas']} días)")
        y_z1.append(ev["w1_usado"] * float(promedios_historicos["z1_promedio"]))
        y_z2.append(ev["w2_usado"] * float(promedios_historicos["z2_promedio"]))
        y_z3.append(ev["w3_usado"] * float(promedios_historicos["z3_promedio"]))
        totales.append(float(promedios_historicos["z_total_promedio"]))

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name=f"w₁·Z₁ Espera ({desc['pct_z1']:.1f}%)",
            x=categorias,
            y=y_z1,
            marker_color="#2563EB",
            text=[f"{v:.2f}" for v in y_z1],
            textposition="inside",
        )
    )
    fig.add_trace(
        go.Bar(
            name=f"w₂·Z₂ Tiempo extra ({desc['pct_z2']:.1f}%)",
            x=categorias,
            y=y_z2,
            marker_color="#DC2626",
            text=[f"{v:.2f}" for v in y_z2],
            textposition="inside",
        )
    )
    fig.add_trace(
        go.Bar(
            name=f"w₃·Z₃ Inactividad ({desc['pct_z3']:.1f}%)",
            x=categorias,
            y=y_z3,
            marker_color="#D97706",
            text=[f"{v:.2f}" for v in y_z3],
            textposition="inside",
        )
    )

    # Anotación con el valor total Z encima de cada barra
    for cat, tot in zip(categorias, totales):
        fig.add_annotation(
            x=cat,
            y=tot,
            text=f"<b>Z = {tot:.2f}</b>",
            showarrow=False,
            yshift=12,
            font=dict(size=12, color="#0F172A"),
        )

    y_max = max(totales) * 1.22 if max(totales) > 0 else 10.0
    fig.update_layout(
        title=dict(text="Descomposición de la función objetivo Z", font=dict(size=15), x=0.0),
        barmode="stack",
        height=360,
        margin=dict(l=20, r=20, t=55, b=40),
        yaxis=dict(title="Contribución ponderada a Z", range=[0, y_max], gridcolor="rgba(148,163,184,0.28)"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0, font=dict(size=11)),
        plot_bgcolor="rgba(248, 250, 252, 0.65)",
    )
    return fig


def construir_grafico_cabinas_evaluacion(
    detalle_cabinas: list[dict[str, Any]],
) -> go.Figure:
    """Compara ocupación efectiva U_c, tiempo inactivo y tiempo extra por cabina."""
    etiquetas = [
        f"{d['cabina_nombre']}<br><sup>{d['colaboradora']}</sup>"
        for d in detalle_cabinas
    ]
    ocupacion = [float(d["ocupacion_efectiva"]) for d in detalle_cabinas]
    inactivo = [float(d["tiempo_inactivo"]) for d in detalle_cabinas]
    extra = [float(d["tiempo_extra"]) for d in detalle_cabinas]

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Ocupación efectiva U_c (min)",
            x=etiquetas,
            y=ocupacion,
            marker_color="#0F766E",
            text=[f"{v:.0f}m" for v in ocupacion],
            textposition="auto",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Tiempo inactivo (min)",
            x=etiquetas,
            y=inactivo,
            marker_color="#94A3B8",
            text=[f"{v:.0f}m" for v in inactivo],
            textposition="auto",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Tiempo extra > T (min)",
            x=etiquetas,
            y=extra,
            marker_color="#DC2626",
            text=[f"{v:.0f}m" for v in extra],
            textposition="auto",
        )
    )

    fig.update_layout(
        title=dict(text="Balance de capacidad por cabina (min)", font=dict(size=15), x=0.0),
        barmode="group",
        height=360,
        margin=dict(l=20, r=20, t=55, b=45),
        yaxis=dict(title="Minutos", gridcolor="rgba(148,163,184,0.28)"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0, font=dict(size=11)),
        plot_bgcolor="rgba(248, 250, 252, 0.65)",
    )
    return fig


def construir_grafico_desviaciones_citas(
    citas: list[dict[str, Any]],
    tau: float,
) -> go.Figure:
    """Visualiza desviación de llegada (a_n - s_n) y espera (I_n - a_n) por cita frente a τ."""
    etiquetas: list[str] = []
    desv_llegada: list[float] = []
    espera: list[float] = []

    for c in citas:
        if c["retraso_llegada_min"] is None and c["espera_min"] is None:
            continue
        etiquetas.append(f"{c['hora_planeada_inicio']} · {c['cliente_nombre'][:14]}")
        desv_llegada.append(float(c["retraso_llegada_min"] or 0.0))
        espera.append(float(c["espera_min"] or 0.0))

    fig = go.Figure()
    if etiquetas:
        fig.add_trace(
            go.Bar(
                name="Desviación llegada (a_n − s_n)",
                x=etiquetas,
                y=desv_llegada,
                marker_color=[
                    "#DC2626" if v > tau else ("#0284C7" if v >= 0 else "#16A34A")
                    for v in desv_llegada
                ],
                text=[f"{v:+.0f}m" for v in desv_llegada],
                textposition="outside",
            )
        )
        fig.add_trace(
            go.Bar(
                name="Espera en sala (I_n − a_n)",
                x=etiquetas,
                y=espera,
                marker_color="#7C3AED",
                text=[f"{v:.0f}m" for v in espera],
                textposition="outside",
            )
        )

    fig.add_hline(
        y=float(tau),
        line_width=2,
        line_dash="dash",
        line_color="#DC2626",
        annotation_text=f"Tolerancia τ = {tau:g} min",
        annotation_position="top left",
        annotation_font=dict(color="#DC2626", size=11),
    )

    fig.update_layout(
        title=dict(text="Puntualidad y espera por cita vs. tolerancia τ", font=dict(size=15), x=0.0),
        barmode="group",
        height=360,
        margin=dict(l=20, r=20, t=55, b=55),
        yaxis=dict(title="Minutos", gridcolor="rgba(148,163,184,0.28)"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0, font=dict(size=11)),
        plot_bgcolor="rgba(248, 250, 252, 0.65)",
    )
    return fig


def construir_grafico_evolucion_z(
    serie: list[dict[str, Any]],
) -> go.Figure:
    """Serie temporal multi-jornada de Z₁, Z₂, Z₃ y Z."""
    fechas = [x["fecha_col"] for x in serie]
    z1 = [float(x["z1"]) for x in serie]
    z2 = [float(x["z2"]) for x in serie]
    z3 = [float(x["z3"]) for x in serie]
    zt = [float(x["z_total"]) for x in serie]

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            name="Z (Función objetivo)",
            x=fechas,
            y=zt,
            mode="lines+markers",
            line=dict(color="#0F172A", width=3),
            marker=dict(size=9),
        )
    )
    fig.add_trace(
        go.Scatter(
            name="Z₁ · Espera prom. (min)",
            x=fechas,
            y=z1,
            mode="lines+markers",
            line=dict(color="#2563EB", width=2, dash="dot"),
        )
    )
    fig.add_trace(
        go.Scatter(
            name="Z₂ · Tiempo extra prom. (min)",
            x=fechas,
            y=z2,
            mode="lines+markers",
            line=dict(color="#DC2626", width=2, dash="dot"),
        )
    )
    fig.add_trace(
        go.Scatter(
            name="Z₃ · Inactividad prom. (min)",
            x=fechas,
            y=z3,
            mode="lines+markers",
            line=dict(color="#D97706", width=2, dash="dot"),
        )
    )

    fig.update_layout(
        title=dict(text="Evolución histórica de indicadores Z₁, Z₂, Z₃ y Z", font=dict(size=15), x=0.0),
        height=350,
        margin=dict(l=20, r=20, t=55, b=45),
        yaxis=dict(title="Valor / Minutos", gridcolor="rgba(148,163,184,0.28)"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0, font=dict(size=11)),
        plot_bgcolor="rgba(248, 250, 252, 0.65)",
    )
    return fig
