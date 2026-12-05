"""Gráficos analíticos Plotly para la vista de Simulación Monte Carlo (Fase 6)."""

from __future__ import annotations

import plotly.graph_objects as go

from engine.simulator import ResultadoSimulacionJornada


_PALETA_ESTRATEGIAS = [
    "#0F172A",
    "#2563EB",
    "#0F766E",
    "#D97706",
    "#7C3AED",
]


def construir_grafico_distribucion_z_real(
    resultado: ResultadoSimulacionJornada,
) -> go.Figure:
    """Histograma de Z simulado para la agenda confirmada con marcador de Z real y mediana."""
    est_real = next(
        (e for e in resultado.estrategias if e.es_real),
        resultado.estrategias[0],
    )
    valores = list(est_real.z_valores)

    fig = go.Figure()
    fig.add_trace(
        go.Histogram(
            x=valores,
            nbinsx=min(30, max(10, int(len(valores) ** 0.5))),
            name="Distribución simulada Z (agenda confirmada)",
            marker_color="rgba(37, 99, 235, 0.55)",
            marker_line=dict(color="#1D4ED8", width=1),
        )
    )

    # Mediana P50
    fig.add_vline(
        x=est_real.stats_z.p50,
        line_width=2,
        line_dash="dot",
        line_color="#475569",
        annotation_text=f"Mediana P50 = {est_real.stats_z.p50:.2f}",
        annotation_position="top right",
        annotation_font=dict(color="#334155", size=11),
    )

    # Z real observado (si la jornada ya está cerrada y evaluada)
    if resultado.z_real_observado is not None:
        pct_txt = (
            f" (P{resultado.percentil_z_real:.1f})"
            if resultado.percentil_z_real is not None
            else ""
        )
        fig.add_vline(
            x=resultado.z_real_observado,
            line_width=3,
            line_color="#DC2626",
            annotation_text=f"Z real = {resultado.z_real_observado:.2f}{pct_txt}",
            annotation_position="top left",
            annotation_font=dict(color="#DC2626", size=12),
        )

    fig.update_layout(
        title=dict(
            text=f"Distribución Monte Carlo de Z ({resultado.n_replicas} réplicas · seed={resultado.seed})",
            font=dict(size=15),
            x=0.0,
        ),
        height=360,
        margin=dict(l=20, r=20, t=55, b=45),
        xaxis=dict(title="Función objetivo Z (menor = mejor)", gridcolor="rgba(148,163,184,0.28)"),
        yaxis=dict(title="Frecuencia (réplicas)", gridcolor="rgba(148,163,184,0.28)"),
        showlegend=False,
        plot_bgcolor="rgba(248, 250, 252, 0.65)",
    )
    return fig


def construir_grafico_boxplot_estrategias(
    resultado: ResultadoSimulacionJornada,
) -> go.Figure:
    """Diagrama de cajas comparando la distribución de Z entre todas las estrategias factibles."""
    fig = go.Figure()
    for idx, est in enumerate(resultado.estrategias):
        color = _PALETA_ESTRATEGIAS[idx % len(_PALETA_ESTRATEGIAS)]
        fig.add_trace(
            go.Box(
                y=list(est.z_valores),
                name=est.nombre,
                marker_color=color,
                boxmean="sd",
            )
        )

    if resultado.z_real_observado is not None:
        fig.add_hline(
            y=resultado.z_real_observado,
            line_width=2,
            line_dash="dash",
            line_color="#DC2626",
            annotation_text=f"Z real observado = {resultado.z_real_observado:.2f}",
            annotation_position="top left",
            annotation_font=dict(color="#DC2626", size=11),
        )

    fig.update_layout(
        title=dict(
            text="Comparación de Z entre estrategias factibles (Box-Plot)",
            font=dict(size=15),
            x=0.0,
        ),
        height=370,
        margin=dict(l=20, r=20, t=55, b=55),
        yaxis=dict(title="Función objetivo Z", gridcolor="rgba(148,163,184,0.28)"),
        showlegend=False,
        plot_bgcolor="rgba(248, 250, 252, 0.65)",
    )
    return fig


def construir_grafico_componentes_estrategias(
    resultado: ResultadoSimulacionJornada,
) -> go.Figure:
    """Compara las medias simuladas de Z₁ (espera), Z₂ (extra) y Z₃ (inactivo) por estrategia."""
    nombres = [e.nombre for e in resultado.estrategias]
    z1_m = [e.stats_z1.media for e in resultado.estrategias]
    z2_m = [e.stats_z2.media for e in resultado.estrategias]
    z3_m = [e.stats_z3.media for e in resultado.estrategias]

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Z₁ · Espera prom. (min)",
            x=nombres,
            y=z1_m,
            marker_color="#2563EB",
            text=[f"{v:.1f}" for v in z1_m],
            textposition="auto",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Z₂ · Tiempo extra prom. (min)",
            x=nombres,
            y=z2_m,
            marker_color="#DC2626",
            text=[f"{v:.1f}" for v in z2_m],
            textposition="auto",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Z₃ · Inactividad prom. (min)",
            x=nombres,
            y=z3_m,
            marker_color="#D97706",
            text=[f"{v:.1f}" for v in z3_m],
            textposition="auto",
        )
    )

    fig.update_layout(
        title=dict(
            text="Desglose promedio simulado de Z₁, Z₂ y Z₃ por estrategia (min)",
            font=dict(size=15),
            x=0.0,
        ),
        barmode="group",
        height=360,
        margin=dict(l=20, r=20, t=55, b=55),
        yaxis=dict(title="Minutos promedio", gridcolor="rgba(148,163,184,0.28)"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0, font=dict(size=11)),
        plot_bgcolor="rgba(248, 250, 252, 0.65)",
    )
    return fig
