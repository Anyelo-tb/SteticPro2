"""Cálculo exacto de métricas operativas Z₁, Z₂, Z₃ y función objetivo Z (SPEC.md sec. 5).

Reglas:
- Sin acceso a base de datos, Streamlit, reloj ni red.
- Tiempos en minutos continuos o enteros desde la apertura (t = 0 hasta T).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from engine.models import CABINAS_VALIDAS, BloqueBuffer, MotorError

ESTADOS_FINALES_VALIDOS: tuple[str, ...] = (
    "atendida",
    "no_asistio",
    "cancelada_tolerancia",
    "cancelada_previa",
)


@dataclass(frozen=True)
class RegistroEjecucionCita:
    """Datos reales ejecutados de una cita confirmada n."""

    cita_id: int | str
    procedimiento_nombre: str
    s_n: int
    c_n: int
    delta_reservado: int
    requiere_maquina: bool
    estado_final: str
    llegada_real: float | None = None  # a_n en minutos desde apertura
    inicio_real: float | None = None   # I_n en minutos desde apertura
    fin_real: float | None = None      # F_n en minutos desde apertura (incluye δ si láser)

    def __post_init__(self) -> None:
        if self.estado_final not in ESTADOS_FINALES_VALIDOS:
            raise MotorError(
                f"Estado final inválido '{self.estado_final}' en cita '{self.cita_id}'."
            )
        if self.estado_final == "atendida":
            if self.llegada_real is None or self.inicio_real is None or self.fin_real is None:
                raise MotorError(
                    f"La cita atendida '{self.cita_id}' requiere llegada_real (a_n), "
                    "inicio_real (I_n) y fin_real (F_n)."
                )
            if self.llegada_real < 0 or self.inicio_real < 0 or self.fin_real < 0:
                raise MotorError(
                    f"Los tiempos reales de la cita '{self.cita_id}' no pueden ser negativos."
                )
            if self.inicio_real < self.llegada_real:
                raise MotorError(
                    f"En la cita '{self.cita_id}', inicio_real (I_n={self.inicio_real:g}) "
                    f"no puede ser anterior a llegada_real (a_n={self.llegada_real:g})."
                )
            if self.fin_real <= self.inicio_real:
                raise MotorError(
                    f"En la cita '{self.cita_id}', fin_real (F_n={self.fin_real:g}) "
                    f"debe ser estrictamente posterior a inicio_real (I_n={self.inicio_real:g})."
                )
        else:
            if self.llegada_real is not None and self.llegada_real < 0:
                raise MotorError(
                    f"La llegada real de la cita '{self.cita_id}' no puede ser negativa."
                )


@dataclass(frozen=True)
class DetalleCabinaMetricas:
    """Desglose operativo por cabina c ∈ {1, 2, 3}."""

    cabina_id: int
    citas_atendidas: int
    fin_ultimo_real: float
    tiempo_extra: float        # max(0, F_max^(c) - T)
    ocupacion_efectiva: float  # U_c dentro de [0, T] \ B
    tiempo_disponible: float   # T - |B|
    tiempo_inactivo: float     # max(0, (T - |B|) - U_c)


@dataclass(frozen=True)
class ResultadoMetricasJornada:
    """Resultado completo de evaluar Z₁, Z₂, Z₃ y Z sobre una jornada."""

    z1_espera_promedio: float
    z2_extra_promedio: float
    z3_inactivo_promedio: float
    z_total: float
    w1: float
    w2: float
    w3: float
    total_citas_confirmadas: int
    citas_atendidas: int
    citas_no_asistio: int
    citas_canceladas_tolerancia: int
    citas_canceladas_previas: int
    duracion_jornada_T: int
    minutos_buffer_B: int
    detalle_cabinas: tuple[DetalleCabinaMetricas, ...]
    advertencias: tuple[str, ...]

    def a_dict(self) -> dict[str, Any]:
        return {
            "z1_espera_promedio": self.z1_espera_promedio,
            "z2_extra_promedio": self.z2_extra_promedio,
            "z3_inactivo_promedio": self.z3_inactivo_promedio,
            "z_total": self.z_total,
            "w1": self.w1,
            "w2": self.w2,
            "w3": self.w3,
            "total_citas_confirmadas": self.total_citas_confirmadas,
            "citas_atendidas": self.citas_atendidas,
            "citas_no_asistio": self.citas_no_asistio,
            "citas_canceladas_tolerancia": self.citas_canceladas_tolerancia,
            "citas_canceladas_previas": self.citas_canceladas_previas,
            "duracion_jornada_T": self.duracion_jornada_T,
            "minutos_buffer_B": self.minutos_buffer_B,
            "detalle_cabinas": [
                {
                    "cabina_id": d.cabina_id,
                    "citas_atendidas": d.citas_atendidas,
                    "fin_ultimo_real": d.fin_ultimo_real,
                    "tiempo_extra": d.tiempo_extra,
                    "ocupacion_efectiva": d.ocupacion_efectiva,
                    "tiempo_disponible": d.tiempo_disponible,
                    "tiempo_inactivo": d.tiempo_inactivo,
                }
                for d in self.detalle_cabinas
            ],
            "advertencias": list(self.advertencias),
        }


def _longitud_union_continua(segmentos: Sequence[tuple[float, float]]) -> float:
    """Devuelve la medida total de la unión de intervalos [a, b] con a < b."""
    validos = sorted((a, b) for a, b in segmentos if b > a)
    if not validos:
        return 0.0
    total = 0.0
    act_ini, act_fin = validos[0]
    for ini, fin in validos[1:]:
        if ini <= act_fin:
            act_fin = max(act_fin, fin)
        else:
            total += act_fin - act_ini
            act_ini, act_fin = ini, fin
    total += act_fin - act_ini
    return total


def _ocupacion_efectiva_en_jornada(
    intervalos_citas: Sequence[tuple[float, float]],
    buffers: Sequence[BloqueBuffer],
    duracion_T: int,
) -> float:
    """Calcula U_c dentro de [0, T] \ B descontando intersecciones con buffers y exceso > T."""
    recortados_T = [
        (max(0.0, ini), min(float(duracion_T), fin))
        for ini, fin in intervalos_citas
        if min(float(duracion_T), fin) > max(0.0, ini)
    ]
    if not recortados_T:
        return 0.0

    activos = recortados_T
    for buf in buffers:
        b_ini, b_fin = float(buf.inicio), float(buf.fin)
        siguientes: list[tuple[float, float]] = []
        for seg_ini, seg_fin in activos:
            if seg_fin <= b_ini or seg_ini >= b_fin:
                siguientes.append((seg_ini, seg_fin))
            else:
                if seg_ini < b_ini:
                    siguientes.append((seg_ini, b_ini))
                if seg_fin > b_fin:
                    siguientes.append((b_fin, seg_fin))
        activos = siguientes

    return _longitud_union_continua(activos)


def calcular_metricas_jornada(
    registros: Sequence[RegistroEjecucionCita],
    *,
    duracion_jornada_T: int,
    buffers: Sequence[BloqueBuffer],
    tau: float,
    w1: float,
    w2: float,
    w3: float,
    cabinas: Sequence[int] = CABINAS_VALIDAS,
) -> ResultadoMetricasJornada:
    """Calcula Z₁, Z₂, Z₃ y Z = w₁·Z₁ + w₂·Z₂ + w₃·Z₃."""
    if duracion_jornada_T <= 0:
        raise MotorError("La duración de la jornada T debe ser mayor que 0.")
    if tau < 0:
        raise MotorError("La tolerancia τ no puede ser negativa.")
    if w1 < 0 or w2 < 0 or w3 < 0 or (w1 + w2 + w3) <= 0:
        raise MotorError("Los pesos w₁, w₂, w₃ deben ser no negativos con suma > 0.")
    if not cabinas:
        raise MotorError("Debe existir al menos una cabina para calcular Z₂ y Z₃.")

    advertencias: list[str] = []
    atendidas = [r for r in registros if r.estado_final == "atendida"]
    no_asistio = sum(1 for r in registros if r.estado_final == "no_asistio")
    canc_tol = sum(1 for r in registros if r.estado_final == "cancelada_tolerancia")
    canc_prev = sum(1 for r in registros if r.estado_final == "cancelada_previa")

    # Alertas de tolerancia τ
    for r in registros:
        if r.llegada_real is not None:
            retraso = r.llegada_real - float(r.s_n)
            if retraso > tau:
                if r.estado_final == "atendida":
                    advertencias.append(
                        f"Cita '{r.cita_id}' ({r.procedimiento_nombre}): llegó con retraso de "
                        f"{retraso:.1f} min (> τ = {tau:g} min) y fue atendida igualmente."
                    )
                elif r.estado_final != "cancelada_tolerancia":
                    advertencias.append(
                        f"Cita '{r.cita_id}' ({r.procedimiento_nombre}): retraso de "
                        f"{retraso:.1f} min supera τ = {tau:g} min."
                    )

    # Z₁: Espera promedio del cliente
    if atendidas:
        esperas = [max(0.0, float(r.inicio_real) - float(r.llegada_real)) for r in atendidas]
        z1 = sum(esperas) / len(esperas)
    else:
        z1 = 0.0
        advertencias.append("No hubo citas atendidas en la jornada; Z₁ se fija en 0.0 min.")

    # |B|: minutos totales de bloques buffer dentro de [0, T]
    segs_buffer = [
        (max(0.0, float(b.inicio)), min(float(duracion_jornada_T), float(b.fin)))
        for b in buffers
    ]
    minutos_buffer = int(round(_longitud_union_continua(segs_buffer)))
    tiempo_disponible_cabina = max(0.0, float(duracion_jornada_T - minutos_buffer))

    # Z₂ y Z₃ por cabina
    detalles_cabina: list[DetalleCabinaMetricas] = []
    for cid in cabinas:
        citas_c = sorted(
            [r for r in atendidas if r.c_n == cid],
            key=lambda x: (float(x.inicio_real), float(x.fin_real)),
        )
        # Advertencia si en ejecución real hubo solapamiento dentro de la misma cabina
        for idx in range(1, len(citas_c)):
            prev_c = citas_c[idx - 1]
            curr_c = citas_c[idx]
            if float(curr_c.inicio_real) < float(prev_c.fin_real):
                advertencias.append(
                    f"Cabina {cid}: solapamiento real entre cita '{prev_c.cita_id}' "
                    f"(fin {float(prev_c.fin_real):g} min) y cita '{curr_c.cita_id}' "
                    f"(inicio {float(curr_c.inicio_real):g} min)."
                )

        if citas_c:
            fin_max = max(float(r.fin_real) for r in citas_c)
            extra = max(0.0, fin_max - float(duracion_jornada_T))
            ocupacion = _ocupacion_efectiva_en_jornada(
                [(float(r.inicio_real), float(r.fin_real)) for r in citas_c],
                buffers,
                duracion_jornada_T,
            )
        else:
            fin_max = 0.0
            extra = 0.0
            ocupacion = 0.0

        inactivo = max(0.0, tiempo_disponible_cabina - ocupacion)
        detalles_cabina.append(
            DetalleCabinaMetricas(
                cabina_id=cid,
                citas_atendidas=len(citas_c),
                fin_ultimo_real=fin_max,
                tiempo_extra=extra,
                ocupacion_efectiva=ocupacion,
                tiempo_disponible=tiempo_disponible_cabina,
                tiempo_inactivo=inactivo,
            )
        )

    n_cabinas = len(detalles_cabina)
    z2 = sum(d.tiempo_extra for d in detalles_cabina) / n_cabinas
    z3 = sum(d.tiempo_inactivo for d in detalles_cabina) / n_cabinas
    z_total = (float(w1) * z1) + (float(w2) * z2) + (float(w3) * z3)

    return ResultadoMetricasJornada(
        z1_espera_promedio=z1,
        z2_extra_promedio=z2,
        z3_inactivo_promedio=z3,
        z_total=z_total,
        w1=float(w1),
        w2=float(w2),
        w3=float(w3),
        total_citas_confirmadas=len(registros),
        citas_atendidas=len(atendidas),
        citas_no_asistio=no_asistio,
        citas_canceladas_tolerancia=canc_tol,
        citas_canceladas_previas=canc_prev,
        duracion_jornada_T=duracion_jornada_T,
        minutos_buffer_B=minutos_buffer,
        detalle_cabinas=tuple(detalles_cabina),
        advertencias=tuple(advertencias),
    )
