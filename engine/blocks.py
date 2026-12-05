"""Cálculo del bloque reservado Δ_i (SPEC.md sección 3.2).

Fórmula:
    Δ_exacto = ρ_i + μ_i + k·σ_i + m_i·δ
    Δ_reservado = ceil(Δ_exacto)   (en minutos enteros hacia arriba)
"""

from __future__ import annotations

import math

from engine.models import CalculoBloque, MotorError, ProcedimientoSpec


def calcular_bloque(
    procedimiento: ProcedimientoSpec,
    *,
    k: float,
    delta: float | None,
) -> CalculoBloque:
    """Calcula Δ_i y devuelve el desglose completo y trazable."""
    if k is None or math.isnan(k) or math.isinf(k) or k < 0:
        raise MotorError("El factor de seguridad k debe ser un número mayor o igual a 0.")

    if procedimiento.requiere_maquina:
        if delta is None or math.isnan(delta) or math.isinf(delta) or delta < 0:
            raise MotorError(
                "El margen de higienización láser δ es obligatorio y no negativo "
                "para procedimientos que requieren máquina láser."
            )
        delta_maquina = float(delta)
        termino_maquina = delta_maquina
    else:
        # Cuando m_i = 0, el término m_i · δ se anula por completo.
        delta_maquina = 0.0 if delta is None else float(delta)
        if delta is not None and (math.isnan(delta) or math.isinf(delta) or delta < 0):
            raise MotorError("El margen δ no puede ser negativo ni inválido.")
        termino_maquina = 0.0

    termino_seguridad = float(k) * float(procedimiento.sigma)
    delta_exacto = (
        float(procedimiento.rho)
        + float(procedimiento.mu)
        + termino_seguridad
        + termino_maquina
    )
    # Redondeo defensivo a 9 decimales antes de ceil para evitar errores de punto flotante
    delta_reservado = int(math.ceil(round(delta_exacto, 9)))
    if delta_reservado <= 0:
        raise MotorError("El bloque reservado Δ debe ser mayor que 0 minutos.")

    if procedimiento.requiere_maquina:
        desglose = (
            f"ρ({procedimiento.rho:g}) + μ({procedimiento.mu:g}) + "
            f"k·σ({k:g}×{procedimiento.sigma:g}={termino_seguridad:g}) + "
            f"δ({termino_maquina:g}) = {delta_exacto:.2f} min → {delta_reservado} min"
        )
    else:
        desglose = (
            f"ρ({procedimiento.rho:g}) + μ({procedimiento.mu:g}) + "
            f"k·σ({k:g}×{procedimiento.sigma:g}={termino_seguridad:g}) "
            f"= {delta_exacto:.2f} min → {delta_reservado} min"
        )

    return CalculoBloque(
        rho=float(procedimiento.rho),
        mu=float(procedimiento.mu),
        k=float(k),
        sigma=float(procedimiento.sigma),
        requiere_maquina=bool(procedimiento.requiere_maquina),
        delta_maquina=delta_maquina,
        termino_seguridad=termino_seguridad,
        termino_maquina=termino_maquina,
        delta_exacto=delta_exacto,
        delta_reservado=delta_reservado,
        desglose_texto=desglose,
    )
