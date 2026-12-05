"""Motor puro de Simulación Monte Carlo y comparación de agendas factibles (Fase 6).

Reglas estrictas de pureza:
- Solo biblioteca estándar (`dataclasses`, `math`, `random`, `typing`) y módulos de `engine`.
- Sin acceso a base de datos, Streamlit, reloj del sistema ni red.
- Determinismo absoluto controlado por `seed` (`random.Random(seed)`).
- Todas las agendas alternativas generadas cumplen estrictamente las restricciones 1–5.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import random
from typing import Any, Sequence

from engine.blocks import calcular_bloque
from engine.calendars import validar_cita_factible
from engine.metrics import (
    RegistroEjecucionCita,
    calcular_metricas_jornada,
)
from engine.models import (
    CABINAS_VALIDAS,
    BloqueBuffer,
    CitaPlaneada,
    MotorError,
    ParametrosPlaneacion,
    ProcedimientoSpec,
)
from engine.planner import planear_solicitud


@dataclass(frozen=True)
class SolicitudSimulacion:
    """Representa una cita confirmada de la jornada a simular y re-planificar."""

    cita_id: int | str
    procedimiento: ProcedimientoSpec
    s_n_real: int
    c_n_real: int
    delta_reservado_real: int
    orden_creacion: int = 0


@dataclass(frozen=True)
class ParametrosSimulacion:
    """Parámetros completos y explícitos requeridos para ejecutar la simulación."""

    duracion_jornada_T: int
    k: float
    delta: float | None
    tau: float
    grilla_g: int
    w1: float
    w2: float
    w3: float
    n_replicas: int
    seed: int
    umbral_muy_favorable: float
    umbral_favorable: float
    umbral_similar: float
    buffers: tuple[BloqueBuffer, ...] = ()
    cabinas: tuple[int, ...] = CABINAS_VALIDAS

    def __post_init__(self) -> None:
        if self.duracion_jornada_T <= 0:
            raise MotorError("La duración de la jornada T debe ser mayor que 0.")
        if self.k < 0:
            raise MotorError("El factor de seguridad k no puede ser negativo.")
        if self.delta is not None and self.delta < 0:
            raise MotorError("El margen de higienización láser δ no puede ser negativo.")
        if self.tau < 0:
            raise MotorError("La tolerancia τ no puede ser negativa.")
        if self.grilla_g <= 0 or self.grilla_g > self.duracion_jornada_T:
            raise MotorError("La grilla de inicio g debe estar en [1, T].")
        if self.w1 < 0 or self.w2 < 0 or self.w3 < 0 or (self.w1 + self.w2 + self.w3) <= 0:
            raise MotorError("Los pesos w₁, w₂, w₃ deben ser no negativos con suma > 0.")
        if self.n_replicas <= 0:
            raise MotorError("El número de réplicas N debe ser mayor que 0.")
        if self.seed < 0:
            raise MotorError("La semilla (seed) debe ser un entero mayor o igual a 0.")
        if not (0.0 <= self.umbral_muy_favorable <= self.umbral_favorable <= self.umbral_similar <= 100.0):
            raise MotorError(
                "Los umbrales percentilares deben cumplir: 0 ≤ muy_favorable ≤ favorable ≤ similar ≤ 100."
            )
        if not self.cabinas:
            raise MotorError("Debe existir al menos una cabina configurada.")


@dataclass(frozen=True)
class AgendaAlternativa:
    """Agenda factible generada para las mismas citas de la jornada."""

    clave: str
    nombre: str
    descripcion: str
    citas: tuple[CitaPlaneada, ...]
    citas_no_asignadas: int
    es_completa: bool


@dataclass(frozen=True)
class EstadisticasDistribucion:
    """Resumen estadístico y percentilar de una muestra de valores."""

    media: float
    desv_est: float
    minimo: float
    p10: float
    p25: float
    p50: float
    p75: float
    p90: float
    maximo: float

    def a_dict(self) -> dict[str, float]:
        return {
            "media": self.media,
            "desv_est": self.desv_est,
            "minimo": self.minimo,
            "p10": self.p10,
            "p25": self.p25,
            "p50": self.p50,
            "p75": self.p75,
            "p90": self.p90,
            "maximo": self.maximo,
        }


@dataclass(frozen=True)
class ResultadoEstrategiaSimulacion:
    """Resultados estocásticos completos de una estrategia de agendamiento."""

    clave: str
    nombre: str
    descripcion: str
    es_real: bool
    citas_programadas: int
    citas_totales: int
    agenda: AgendaAlternativa
    z_valores: tuple[float, ...]
    z1_valores: tuple[float, ...]
    z2_valores: tuple[float, ...]
    z3_valores: tuple[float, ...]
    stats_z: EstadisticasDistribucion
    stats_z1: EstadisticasDistribucion
    stats_z2: EstadisticasDistribucion
    stats_z3: EstadisticasDistribucion
    tasa_asistencia_prom: float
    tasa_cancel_tolerancia_prom: float

    def a_dict_resumen(self) -> dict[str, Any]:
        return {
            "clave": self.clave,
            "nombre": self.nombre,
            "descripcion": self.descripcion,
            "es_real": self.es_real,
            "citas_programadas": self.citas_programadas,
            "citas_totales": self.citas_totales,
            "stats_z": self.stats_z.a_dict(),
            "stats_z1": self.stats_z1.a_dict(),
            "stats_z2": self.stats_z2.a_dict(),
            "stats_z3": self.stats_z3.a_dict(),
            "tasa_asistencia_prom": self.tasa_asistencia_prom,
            "tasa_cancel_tolerancia_prom": self.tasa_cancel_tolerancia_prom,
        }


@dataclass(frozen=True)
class ResultadoSimulacionJornada:
    """Resultado completo de la corrida Monte Carlo sobre una jornada."""

    seed: int
    n_replicas: int
    z_real_observado: float | None
    percentil_z_real: float | None
    clasificacion_z_real: str | None
    clasificacion_codigo: str | None
    estrategias: tuple[ResultadoEstrategiaSimulacion, ...]

    def a_dict_resumen(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "n_replicas": self.n_replicas,
            "z_real_observado": self.z_real_observado,
            "percentil_z_real": self.percentil_z_real,
            "clasificacion_z_real": self.clasificacion_z_real,
            "clasificacion_codigo": self.clasificacion_codigo,
            "estrategias": [e.a_dict_resumen() for e in self.estrategias],
        }


# ---------------------------------------------------------------------------
# Utilidades estadísticas puras
# ---------------------------------------------------------------------------


def _percentil_lineal(valores_ordenados: Sequence[float], q: float) -> float:
    """Calcula el percentil q in [0, 100] por interpolación lineal estándar."""
    n = len(valores_ordenados)
    if n == 0:
        return 0.0
    if n == 1:
        return float(valores_ordenados[0])
    pos = (q / 100.0) * (n - 1)
    idx_inf = int(math.floor(pos))
    idx_sup = int(math.ceil(pos))
    if idx_inf == idx_sup:
        return float(valores_ordenados[idx_inf])
    frac = pos - idx_inf
    return float(valores_ordenados[idx_inf]) * (1.0 - frac) + float(valores_ordenados[idx_sup]) * frac


def resumir_distribucion(valores: Sequence[float]) -> EstadisticasDistribucion:
    """Calcula media, desviación estándar muestral y percentiles clave."""
    if not valores:
        return EstadisticasDistribucion(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    ordenados = sorted(float(v) for v in valores)
    n = len(ordenados)
    media = sum(ordenados) / n
    if n > 1:
        var = sum((x - media) ** 2 for x in ordenados) / (n - 1)
        de = math.sqrt(max(0.0, var))
    else:
        de = 0.0
    return EstadisticasDistribucion(
        media=media,
        desv_est=de,
        minimo=ordenados[0],
        p10=_percentil_lineal(ordenados, 10.0),
        p25=_percentil_lineal(ordenados, 25.0),
        p50=_percentil_lineal(ordenados, 50.0),
        p75=_percentil_lineal(ordenados, 75.0),
        p90=_percentil_lineal(ordenados, 90.0),
        maximo=ordenados[-1],
    )


def calcular_percentil_empirico(valor: float, muestra: Sequence[float]) -> float:
    """Devuelve el porcentaje (0..100) de valores simulados <= valor (menor Z = mejor)."""
    if not muestra:
        return 0.0
    menores_o_iguales = sum(1 for x in muestra if float(x) <= float(valor) + 1e-9)
    return (menores_o_iguales / len(muestra)) * 100.0


def clasificar_desempeno_z(
    percentil: float,
    *,
    umbral_muy_favorable: float,
    umbral_favorable: float,
    umbral_similar: float,
) -> tuple[str, str]:
    """Clasifica el Z real frente a la distribución simulada según los umbrales configurados."""
    if percentil <= umbral_muy_favorable:
        return ("muy_favorable", f"Muy favorable (≤ P{umbral_muy_favorable:g})")
    if percentil <= umbral_favorable:
        return ("favorable", f"Favorable (≤ P{umbral_favorable:g})")
    if percentil <= umbral_similar:
        return ("similar", f"Similar al comportamiento esperado (≤ P{umbral_similar:g})")
    return ("desfavorable", f"Desfavorable (> P{umbral_similar:g})")


# ---------------------------------------------------------------------------
# Generación de agendas alternativas factibles (Restricciones 1–5)
# ---------------------------------------------------------------------------


def _construir_agenda_heuristica(
    solicitudes: Sequence[SolicitudSimulacion],
    params_plan: ParametrosPlaneacion,
    *,
    clave: str,
    nombre: str,
    descripcion: str,
) -> AgendaAlternativa:
    """Re-planifica una lista ordenada de solicitudes usando la heurística Best-Fit + Least-Loaded."""
    asignadas: list[CitaPlaneada] = []
    no_asignadas = 0

    for sol in solicitudes:
        res = planear_solicitud(
            sol.procedimiento,
            params_plan,
            asignadas,
            num_alternativas=0,
        )
        if res.disponible and res.recomendada is not None:
            cand = res.recomendada
            verif = validar_cita_factible(
                s_n=cand.s_n,
                c_n=cand.c_n,
                delta_reservado=cand.delta_reservado,
                requiere_maquina=sol.procedimiento.requiere_maquina,
                citas_existentes=asignadas,
                buffers=params_plan.buffers,
                duracion_jornada_T=params_plan.duracion_jornada_T,
                cabinas_validas=params_plan.cabinas,
            )
            if verif.factible:
                asignadas.append(
                    CitaPlaneada(
                        id=sol.cita_id,
                        procedimiento_id=sol.procedimiento.id,
                        s_n=cand.s_n,
                        c_n=cand.c_n,
                        delta_reservado=cand.delta_reservado,
                        requiere_maquina=sol.procedimiento.requiere_maquina,
                        delta_exacto=res.bloque.delta_exacto,
                    )
                )
            else:
                no_asignadas += 1
        else:
            no_asignadas += 1

    return AgendaAlternativa(
        clave=clave,
        nombre=nombre,
        descripcion=descripcion,
        citas=tuple(asignadas),
        citas_no_asignadas=no_asignadas,
        es_completa=(no_asignadas == 0),
    )


def _construir_agenda_first_fit(
    solicitudes: Sequence[SolicitudSimulacion],
    params_plan: ParametrosPlaneacion,
) -> AgendaAlternativa:
    """Asigna cada solicitud en el primer inicio s_n (grilla g) y cabina más temprana factible."""
    asignadas: list[CitaPlaneada] = []
    no_asignadas = 0

    for sol in solicitudes:
        bloque = calcular_bloque(sol.procedimiento, k=params_plan.k, delta=params_plan.delta)
        delta_res = bloque.delta_reservado
        colocada = False

        for s_n in range(0, params_plan.duracion_jornada_T - delta_res + 1, params_plan.grilla_g):
            for c_n in params_plan.cabinas:
                verif = validar_cita_factible(
                    s_n=s_n,
                    c_n=c_n,
                    delta_reservado=delta_res,
                    requiere_maquina=sol.procedimiento.requiere_maquina,
                    citas_existentes=asignadas,
                    buffers=params_plan.buffers,
                    duracion_jornada_T=params_plan.duracion_jornada_T,
                    cabinas_validas=params_plan.cabinas,
                )
                if verif.factible:
                    asignadas.append(
                        CitaPlaneada(
                            id=sol.cita_id,
                            procedimiento_id=sol.procedimiento.id,
                            s_n=s_n,
                            c_n=c_n,
                            delta_reservado=delta_res,
                            requiere_maquina=sol.procedimiento.requiere_maquina,
                            delta_exacto=bloque.delta_exacto,
                        )
                    )
                    colocada = True
                    break
            if colocada:
                break

        if not colocada:
            no_asignadas += 1

    return AgendaAlternativa(
        clave="first_fit_temprano",
        nombre="First-Fit temprano",
        descripcion="Asigna cada cita al primer horario factible disponible sin optimizar sobrante ni balanceo.",
        citas=tuple(asignadas),
        citas_no_asignadas=no_asignadas,
        es_completa=(no_asignadas == 0),
    )


def _construir_agenda_aleatoria_factible(
    solicitudes: Sequence[SolicitudSimulacion],
    params_plan: ParametrosPlaneacion,
    rng: random.Random,
) -> AgendaAlternativa:
    """Genera una agenda alternativa aleatoria factible bajo restricciones 1–5."""
    orden = list(solicitudes)
    rng.shuffle(orden)

    asignadas: list[CitaPlaneada] = []
    no_asignadas = 0

    for sol in orden:
        bloque = calcular_bloque(sol.procedimiento, k=params_plan.k, delta=params_plan.delta)
        delta_res = bloque.delta_reservado
        candidatas: list[tuple[int, int]] = []

        for s_n in range(0, params_plan.duracion_jornada_T - delta_res + 1, params_plan.grilla_g):
            for c_n in params_plan.cabinas:
                verif = validar_cita_factible(
                    s_n=s_n,
                    c_n=c_n,
                    delta_reservado=delta_res,
                    requiere_maquina=sol.procedimiento.requiere_maquina,
                    citas_existentes=asignadas,
                    buffers=params_plan.buffers,
                    duracion_jornada_T=params_plan.duracion_jornada_T,
                    cabinas_validas=params_plan.cabinas,
                )
                if verif.factible:
                    candidatas.append((s_n, c_n))

        if candidatas:
            s_sel, c_sel = rng.choice(candidatas)
            asignadas.append(
                CitaPlaneada(
                    id=sol.cita_id,
                    procedimiento_id=sol.procedimiento.id,
                    s_n=s_sel,
                    c_n=c_sel,
                    delta_reservado=delta_res,
                    requiere_maquina=sol.procedimiento.requiere_maquina,
                    delta_exacto=bloque.delta_exacto,
                )
            )
        else:
            no_asignadas += 1

    return AgendaAlternativa(
        clave="aleatoria_factible",
        nombre="Asignación aleatoria factible",
        descripcion="Combinación factible seleccionada al azar (controlada por seed) respetando restricciones 1–5.",
        citas=tuple(asignadas),
        citas_no_asignadas=no_asignadas,
        es_completa=(no_asignadas == 0),
    )


def generar_agendas_alternativas(
    solicitudes: Sequence[SolicitudSimulacion],
    params: ParametrosSimulacion,
) -> list[AgendaAlternativa]:
    """Construye la agenda real y las estrategias alternativas factibles para comparar."""
    if not solicitudes:
        raise MotorError("Se requiere al menos una solicitud/cita para ejecutar la simulación.")

    params_plan = ParametrosPlaneacion(
        duracion_jornada_T=params.duracion_jornada_T,
        k=params.k,
        delta=params.delta,
        grilla_g=params.grilla_g,
        buffers=params.buffers,
        cabinas=params.cabinas,
    )

    # 1. Agenda real confirmada de la jornada
    citas_reales = tuple(
        CitaPlaneada(
            id=s.cita_id,
            procedimiento_id=s.procedimiento.id,
            s_n=s.s_n_real,
            c_n=s.c_n_real,
            delta_reservado=s.delta_reservado_real,
            requiere_maquina=s.procedimiento.requiere_maquina,
        )
        for s in solicitudes
    )
    agenda_real = AgendaAlternativa(
        clave="agenda_real",
        nombre="Agenda confirmada de la jornada",
        descripcion="Horario y cabina exactamente confirmados para las citas de la jornada.",
        citas=citas_reales,
        citas_no_asignadas=0,
        es_completa=True,
    )

    # 2. Heurística constructiva en orden de llegada/creación
    ordenadas_llegada = sorted(solicitudes, key=lambda s: (s.orden_creacion, str(s.cita_id)))
    agenda_heur_llegada = _construir_agenda_heuristica(
        ordenadas_llegada,
        params_plan,
        clave="heuristica_llegada",
        nombre="Heurística Best-Fit (orden llegada)",
        descripcion="Re-planificación en línea con Best-Fit + Least-Loaded siguiendo el orden de solicitud.",
    )

    # 3. Heurística constructiva ordenada por mayor bloque Δ_i (LPT)
    ordenadas_lpt = sorted(
        solicitudes,
        key=lambda s: (
            -calcular_bloque(s.procedimiento, k=params.k, delta=params.delta).delta_reservado,
            s.orden_creacion,
            str(s.cita_id),
        ),
    )
    agenda_heur_lpt = _construir_agenda_heuristica(
        ordenadas_lpt,
        params_plan,
        clave="heuristica_lpt",
        nombre="Heurística Best-Fit (mayor duración Δ)",
        descripcion="Re-planificación con Best-Fit + Least-Loaded priorizando primero los bloques Δ más largos.",
    )

    # 4. First-Fit temprano
    agenda_ff = _construir_agenda_first_fit(ordenadas_llegada, params_plan)

    # 5. Asignación aleatoria factible (determinista con rng derivado de seed)
    rng_agenda = random.Random(params.seed + 104729)
    agenda_rand = _construir_agenda_aleatoria_factible(ordenadas_llegada, params_plan, rng_agenda)

    return [
        agenda_real,
        agenda_heur_llegada,
        agenda_heur_lpt,
        agenda_ff,
        agenda_rand,
    ]


# ---------------------------------------------------------------------------
# Simulación estocástica de una réplica sobre una agenda factible
# ---------------------------------------------------------------------------


def _ajustar_inicio_fuera_de_buffers(
    instante: float,
    buffers: Sequence[BloqueBuffer],
) -> float:
    """Si un inicio cae dentro de un bloque buffer [b_ini, b_fin), lo desplaza al fin del buffer."""
    t = float(instante)
    cambio = True
    while cambio:
        cambio = False
        for b in buffers:
            if float(b.inicio) <= t < float(b.fin):
                t = float(b.fin)
                cambio = True
    return t


def _simular_una_replica_agenda(
    agenda: AgendaAlternativa,
    procs_por_cita: dict[int | str, ProcedimientoSpec],
    escenario_citas: dict[int | str, tuple[float, float]],
    params: ParametrosSimulacion,
) -> tuple[float, float, float, float, float, float]:
    """Ejecuta una réplica estocástica sobre una agenda y devuelve (Z, Z1, Z2, Z3, tasa_asist, tasa_canc_tol)."""
    citas_ord = sorted(agenda.citas, key=lambda c: (c.s_n, c.c_n, str(c.id)))

    libre_cabina: dict[int, float] = {c: 0.0 for c in params.cabinas}
    libre_maquina: float = 0.0
    registros: list[RegistroEjecucionCita] = []

    for cita in citas_ord:
        proc = procs_por_cita[cita.id]
        desfase_llegada, duracion_clinica_sim = escenario_citas[cita.id]
        a_n = max(0.0, float(cita.s_n) + desfase_llegada)
        retraso = a_n - float(cita.s_n)

        if retraso > params.tau:
            registros.append(
                RegistroEjecucionCita(
                    cita_id=cita.id,
                    procedimiento_nombre=proc.nombre,
                    s_n=cita.s_n,
                    c_n=cita.c_n,
                    delta_reservado=cita.delta_reservado,
                    requiere_maquina=proc.requiere_maquina,
                    estado_final="cancelada_tolerancia",
                    llegada_real=a_n,
                )
            )
            continue

        # El cliente espera hasta que lleguen él/ella, su cabina y (si aplica) la máquina láser
        inicio_candidato = max(a_n, libre_cabina[cita.c_n])
        if proc.requiere_maquina:
            inicio_candidato = max(inicio_candidato, libre_maquina)
        inicio_real = _ajustar_inicio_fuera_de_buffers(inicio_candidato, params.buffers)

        margen_maq = float(params.delta or 0.0) if proc.requiere_maquina else 0.0
        duracion_total_ocupacion = float(proc.rho) + duracion_clinica_sim + margen_maq
        fin_real = inicio_real + duracion_total_ocupacion

        libre_cabina[cita.c_n] = fin_real
        if proc.requiere_maquina:
            libre_maquina = fin_real

        registros.append(
            RegistroEjecucionCita(
                cita_id=cita.id,
                procedimiento_nombre=proc.nombre,
                s_n=cita.s_n,
                c_n=cita.c_n,
                delta_reservado=cita.delta_reservado,
                requiere_maquina=proc.requiere_maquina,
                estado_final="atendida",
                llegada_real=a_n,
                inicio_real=inicio_real,
                fin_real=fin_real,
            )
        )

    metricas = calcular_metricas_jornada(
        registros,
        duracion_jornada_T=params.duracion_jornada_T,
        buffers=params.buffers,
        tau=params.tau,
        w1=params.w1,
        w2=params.w2,
        w3=params.w3,
        cabinas=params.cabinas,
    )
    tot = max(1, metricas.total_citas_confirmadas)
    tasa_asist = (metricas.citas_atendidas / tot) * 100.0
    tasa_canc_tol = (metricas.citas_canceladas_tolerancia / tot) * 100.0
    return (
        metricas.z_total,
        metricas.z1_espera_promedio,
        metricas.z2_extra_promedio,
        metricas.z3_inactivo_promedio,
        tasa_asist,
        tasa_canc_tol,
    )


def simular_jornada_monte_carlo(
    solicitudes: Sequence[SolicitudSimulacion],
    params: ParametrosSimulacion,
    *,
    z_real_observado: float | None = None,
) -> ResultadoSimulacionJornada:
    """Ejecuta N réplicas Monte Carlo deterministas (seed) comparando agendas factibles."""
    if not solicitudes:
        raise MotorError("No hay citas confirmadas para simular en esta jornada.")

    agendas = generar_agendas_alternativas(solicitudes, params)
    procs_por_cita = {s.cita_id: s.procedimiento for s in solicitudes}
    solicitudes_ord = sorted(solicitudes, key=lambda s: (s.orden_creacion, str(s.cita_id)))

    # Pre-generar los N escenarios estocásticos con Common Random Numbers (CRN)
    # para que todas las estrategias se evalúen bajo exactamente las mismas realizaciones.
    rng = random.Random(params.seed)
    sigma_llegada = max(1.0, float(params.tau) * 0.45)
    escenarios: list[dict[int | str, tuple[float, float]]] = []
    for _ in range(params.n_replicas):
        esc_r: dict[int | str, tuple[float, float]] = {}
        for sol in solicitudes_ord:
            desfase = rng.gauss(0.0, sigma_llegada)
            dur_clinica = rng.gauss(sol.procedimiento.mu, sol.procedimiento.sigma)
            dur_clinica = max(1.0, dur_clinica)
            esc_r[sol.cita_id] = (desfase, dur_clinica)
        escenarios.append(esc_r)

    resultados_estrategias: list[ResultadoEstrategiaSimulacion] = []
    for ag in agendas:
        z_vals: list[float] = []
        z1_vals: list[float] = []
        z2_vals: list[float] = []
        z3_vals: list[float] = []
        asist_vals: list[float] = []
        canc_vals: list[float] = []

        for esc_r in escenarios:
            zt, z1, z2, z3, t_asist, t_canc = _simular_una_replica_agenda(
                ag,
                procs_por_cita,
                esc_r,
                params,
            )
            z_vals.append(zt)
            z1_vals.append(z1)
            z2_vals.append(z2)
            z3_vals.append(z3)
            asist_vals.append(t_asist)
            canc_vals.append(t_canc)

        resultados_estrategias.append(
            ResultadoEstrategiaSimulacion(
                clave=ag.clave,
                nombre=ag.nombre,
                descripcion=ag.descripcion,
                es_real=(ag.clave == "agenda_real"),
                citas_programadas=len(ag.citas),
                citas_totales=len(solicitudes),
                agenda=ag,
                z_valores=tuple(z_vals),
                z1_valores=tuple(z1_vals),
                z2_valores=tuple(z2_vals),
                z3_valores=tuple(z3_vals),
                stats_z=resumir_distribucion(z_vals),
                stats_z1=resumir_distribucion(z1_vals),
                stats_z2=resumir_distribucion(z2_vals),
                stats_z3=resumir_distribucion(z3_vals),
                tasa_asistencia_prom=sum(asist_vals) / len(asist_vals),
                tasa_cancel_tolerancia_prom=sum(canc_vals) / len(canc_vals),
            )
        )

    percentil_real: float | None = None
    clasif_texto: str | None = None
    clasif_cod: str | None = None

    if z_real_observado is not None:
        # Comparamos Z_real observado frente a las realizaciones estocásticas de la agenda confirmada
        est_real = next((e for e in resultados_estrategias if e.es_real), resultados_estrategias[0])
        percentil_real = calcular_percentil_empirico(float(z_real_observado), est_real.z_valores)
        clasif_cod, clasif_texto = clasificar_desempeno_z(
            percentil_real,
            umbral_muy_favorable=params.umbral_muy_favorable,
            umbral_favorable=params.umbral_favorable,
            umbral_similar=params.umbral_similar,
        )

    return ResultadoSimulacionJornada(
        seed=params.seed,
        n_replicas=params.n_replicas,
        z_real_observado=float(z_real_observado) if z_real_observado is not None else None,
        percentil_z_real=percentil_real,
        clasificacion_z_real=clasif_texto,
        clasificacion_codigo=clasif_cod,
        estrategias=tuple(resultados_estrategias),
    )
