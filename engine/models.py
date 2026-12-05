"""Estructuras de datos puras del motor matemático de SteticPro.

Reglas:
- Solo tipos inmutables (frozen dataclasses) y biblioteca estándar.
- Todos los instantes de tiempo están en minutos desde la apertura (t = 0 hasta T).
- Sin valores por defecto inventados para parámetros del modelo.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


CABINAS_VALIDAS: tuple[int, int, int] = (1, 2, 3)


class MotorError(ValueError):
    """Error de validación en los insumos del motor matemático."""


@dataclass(frozen=True)
class Intervalo:
    """Intervalo semiabierto [inicio, fin) en minutos desde la apertura."""

    inicio: int
    fin: int

    def __post_init__(self) -> None:
        if self.inicio < 0:
            raise MotorError("El inicio de un intervalo no puede ser negativo.")
        if self.fin <= self.inicio:
            raise MotorError("El fin de un intervalo debe ser estrictamente mayor que el inicio.")

    @property
    def duracion(self) -> int:
        return self.fin - self.inicio

    def se_solapa_con(self, otro: Intervalo) -> bool:
        """Devuelve True si [a, b) y [c, d) tienen intersección de longitud positiva."""
        return self.inicio < otro.fin and otro.inicio < self.fin


@dataclass(frozen=True)
class BloqueBuffer:
    """Bloque fijo no asignable B dentro de [0, T], en minutos desde la apertura."""

    inicio: int
    fin: int
    etiqueta: str = ""

    def __post_init__(self) -> None:
        if self.inicio < 0:
            raise MotorError("El inicio de un bloque buffer no puede ser negativo.")
        if self.fin <= self.inicio:
            raise MotorError("El fin de un bloque buffer debe ser mayor que su inicio.")

    @property
    def intervalo(self) -> Intervalo:
        return Intervalo(self.inicio, self.fin)

    @property
    def duracion(self) -> int:
        return self.fin - self.inicio


@dataclass(frozen=True)
class ProcedimientoSpec:
    """Especificación matemática de un procedimiento i."""

    id: int | str
    nombre: str
    mu: float
    sigma: float
    rho: float
    requiere_maquina: bool

    def __post_init__(self) -> None:
        if self.mu <= 0:
            raise MotorError("La media nominal μ debe ser estrictamente mayor que 0.")
        if self.sigma < 0:
            raise MotorError("La desviación estándar σ no puede ser negativa.")
        if self.rho < 0:
            raise MotorError("El tiempo de alistamiento y bioseguridad ρ no puede ser negativo.")


@dataclass(frozen=True)
class ParametrosPlaneacion:
    """Parámetros requeridos por el motor de planeación para una jornada.

    Ningún parámetro del modelo tiene valor por defecto: todos deben ser
    suministrados explícitamente por el usuario/llamador.
    """

    duracion_jornada_T: int
    k: float
    delta: float | None
    grilla_g: int
    buffers: tuple[BloqueBuffer, ...] = ()
    cabinas: tuple[int, ...] = CABINAS_VALIDAS

    def __post_init__(self) -> None:
        if self.duracion_jornada_T <= 0:
            raise MotorError("La duración de la jornada T debe ser mayor que 0.")
        if self.k < 0:
            raise MotorError("El factor de seguridad k no puede ser negativo.")
        if self.delta is not None and self.delta < 0:
            raise MotorError("El margen de higienización láser δ no puede ser negativo.")
        if self.grilla_g <= 0:
            raise MotorError("La grilla de inicio g debe ser un entero mayor que 0.")
        if self.grilla_g > self.duracion_jornada_T:
            raise MotorError("La grilla de inicio g no puede superar T.")
        if not self.cabinas:
            raise MotorError("Debe existir al menos una cabina configurada.")
        for b in self.buffers:
            if b.fin > self.duracion_jornada_T:
                raise MotorError(
                    f"El bloque buffer '{b.etiqueta}' [{b.inicio}, {b.fin}) excede T={self.duracion_jornada_T}."
                )


@dataclass(frozen=True)
class CalculoBloque:
    """Desglose completo y trazable del bloque reservado Δ_i."""

    rho: float
    mu: float
    k: float
    sigma: float
    requiere_maquina: bool
    delta_maquina: float
    termino_seguridad: float
    termino_maquina: float
    delta_exacto: float
    delta_reservado: int
    desglose_texto: str

    def a_dict(self) -> dict[str, Any]:
        return {
            "rho": self.rho,
            "mu": self.mu,
            "k": self.k,
            "sigma": self.sigma,
            "requiere_maquina": self.requiere_maquina,
            "delta_maquina": self.delta_maquina,
            "termino_seguridad": self.termino_seguridad,
            "termino_maquina": self.termino_maquina,
            "delta_exacto": self.delta_exacto,
            "delta_reservado": self.delta_reservado,
            "desglose_texto": self.desglose_texto,
        }


@dataclass(frozen=True)
class CitaPlaneada:
    """Cita confirmada dentro de la agenda planeada de un día."""

    id: int | str
    procedimiento_id: int | str
    s_n: int
    c_n: int
    delta_reservado: int
    requiere_maquina: bool
    delta_exacto: float | None = None

    def __post_init__(self) -> None:
        if self.delta_reservado <= 0:
            raise MotorError("El bloque reservado Δ de una cita debe ser mayor que 0.")

    @property
    def fin_reservado(self) -> int:
        return self.s_n + self.delta_reservado

    @property
    def intervalo(self) -> Intervalo:
        return Intervalo(self.s_n, self.fin_reservado)


@dataclass(frozen=True)
class ResultadoFactibilidad:
    """Resultado de verificar las restricciones 1–5 del modelo."""

    factible: bool
    violaciones: tuple[str, ...]


@dataclass(frozen=True)
class FranjaCandidata:
    """Franja factible (s_n, c_n) evaluada por la heurística constructiva."""

    s_n: int
    c_n: int
    delta_reservado: int
    hueco_inicio: int
    hueco_fin: int
    sobrante: int
    carga_cabina: int

    @property
    def fin_reservado(self) -> int:
        return self.s_n + self.delta_reservado

    @property
    def clave_orden(self) -> tuple[int, int, int, int]:
        """Orden determinista: Best-Fit → Least-Loaded → inicio temprano → menor cabina."""
        return (self.sobrante, self.carga_cabina, self.s_n, self.c_n)

    def a_dict(self) -> dict[str, Any]:
        return {
            "s_n": self.s_n,
            "c_n": self.c_n,
            "fin_reservado": self.fin_reservado,
            "delta_reservado": self.delta_reservado,
            "hueco_inicio": self.hueco_inicio,
            "hueco_fin": self.hueco_fin,
            "sobrante": self.sobrante,
            "carga_cabina": self.carga_cabina,
        }


@dataclass(frozen=True)
class RegistroDecision:
    """Trazabilidad académica de por qué la heurística eligió una franja."""

    bloque: CalculoBloque
    total_franjas_factibles: int
    sobrante_elegida: int | None
    carga_cabina_elegida: int | None
    regla_decisoria: str
    explicacion: str

    def a_dict(self) -> dict[str, Any]:
        return {
            "bloque": self.bloque.a_dict(),
            "total_franjas_factibles": self.total_franjas_factibles,
            "sobrante_elegida": self.sobrante_elegida,
            "carga_cabina_elegida": self.carga_cabina_elegida,
            "regla_decisoria": self.regla_decisoria,
            "explicacion": self.explicacion,
        }


@dataclass(frozen=True)
class ResultadoPlaneacion:
    """Salida completa de la heurística constructiva para una solicitud."""

    disponible: bool
    bloque: CalculoBloque
    recomendada: FranjaCandidata | None
    alternativas: tuple[FranjaCandidata, ...]
    todas_factibles: tuple[FranjaCandidata, ...]
    registro_decision: RegistroDecision


@dataclass(frozen=True)
class SugerenciaDia:
    """Disponibilidad encontrada en un día posterior cuando no hay cupo en la fecha pedida."""

    etiqueta_dia: Any
    recomendada: FranjaCandidata
    total_franjas_factibles: int
