"""Calendarios de cabinas, máquina láser, huecos libres y verificación de restricciones 1–5."""

from __future__ import annotations

from typing import Sequence

from engine.models import (
    CABINAS_VALIDAS,
    BloqueBuffer,
    CitaPlaneada,
    Intervalo,
    ResultadoFactibilidad,
)


def _unir_intervalos(intervalos: Sequence[Intervalo]) -> list[Intervalo]:
    """Fusiona intervalos solapados o contiguos y los devuelve ordenados por inicio."""
    if not intervalos:
        return []
    ordenados = sorted(intervalos, key=lambda it: (it.inicio, it.fin))
    fusionados: list[Intervalo] = [ordenados[0]]
    for actual in ordenados[1:]:
        ultimo = fusionados[-1]
        if actual.inicio <= ultimo.fin:
            fusionados[-1] = Intervalo(ultimo.inicio, max(ultimo.fin, actual.fin))
        else:
            fusionados.append(actual)
    return fusionados


def calcular_huecos_cabina(
    citas: Sequence[CitaPlaneada],
    buffers: Sequence[BloqueBuffer],
    duracion_jornada_T: int,
    cabina_id: int,
) -> list[Intervalo]:
    """Devuelve los huecos libres de una cabina dentro de [0, T].

    Tanto las citas confirmadas de esa cabina como los bloques buffer B
    ocupan el calendario y actúan como bordes de cada hueco libre.
    """
    ocupados: list[Intervalo] = [b.intervalo for b in buffers]
    for cita in citas:
        if cita.c_n == cabina_id:
            ocupados.append(cita.intervalo)

    if not ocupados:
        return [Intervalo(0, duracion_jornada_T)]

    fusionados = _unir_intervalos(ocupados)
    huecos: list[Intervalo] = []
    cursor = 0
    for bloque in fusionados:
        if bloque.inicio > cursor:
            huecos.append(Intervalo(cursor, min(bloque.inicio, duracion_jornada_T)))
        cursor = max(cursor, bloque.fin)
        if cursor >= duracion_jornada_T:
            break

    if cursor < duracion_jornada_T:
        huecos.append(Intervalo(cursor, duracion_jornada_T))
    return huecos


def calcular_ocupacion_maquina(citas: Sequence[CitaPlaneada]) -> list[Intervalo]:
    """Devuelve los intervalos ocupados en el calendario global de la máquina láser."""
    intervalos = [c.intervalo for c in citas if c.requiere_maquina]
    return sorted(intervalos, key=lambda it: (it.inicio, it.fin))


def maquina_libre_en(
    citas: Sequence[CitaPlaneada],
    inicio: int,
    fin: int,
) -> bool:
    """Devuelve True si la máquina láser está completamente libre en [inicio, fin)."""
    candidato = Intervalo(inicio, fin)
    for cita in citas:
        if cita.requiere_maquina and candidato.se_solapa_con(cita.intervalo):
            return False
    return True


def carga_por_cabina(
    citas: Sequence[CitaPlaneada],
    cabinas: Sequence[int] = CABINAS_VALIDAS,
) -> dict[int, int]:
    """Devuelve el total de minutos reservados en el día para cada cabina."""
    cargas = {c: 0 for c in cabinas}
    for cita in citas:
        if cita.c_n in cargas:
            cargas[cita.c_n] += cita.delta_reservado
    return cargas


def validar_cita_factible(
    *,
    s_n: int,
    c_n: int,
    delta_reservado: int,
    requiere_maquina: bool,
    citas_existentes: Sequence[CitaPlaneada],
    buffers: Sequence[BloqueBuffer],
    duracion_jornada_T: int,
    cabinas_validas: Sequence[int] = CABINAS_VALIDAS,
) -> ResultadoFactibilidad:
    """Verifica explícitamente las restricciones 1–5 del modelo (SPEC.md sección 3.3).

    Se utiliza tanto para asegurar la factibilidad de la heurística como para
    validar agendamientos manuales (override) y agendas simuladas.
    """
    violaciones: list[str] = []

    if delta_reservado <= 0:
        violaciones.append("El bloque reservado Δ debe ser mayor que 0 minutos.")

    # Restricción 4: s_n >= 0
    if s_n < 0:
        violaciones.append(
            f"Restricción 4 violada: el inicio programado ({s_n} min) es anterior a la apertura (t = 0)."
        )

    # Restricción 5: s_n + Δ <= T
    fin = s_n + delta_reservado
    if fin > duracion_jornada_T:
        violaciones.append(
            f"Restricción 5 violada: el bloque [{s_n}, {fin}) excede el cierre de la jornada (T = {duracion_jornada_T} min)."
        )

    # Restricción 1 (parte A): cabina válida dentro de {1, 2, 3}
    if c_n not in cabinas_validas:
        violaciones.append(
            f"Restricción 1 violada: la cabina {c_n} no pertenece al conjunto válido {tuple(cabinas_validas)}."
        )

    # Solo podemos construir Intervalo válido si s_n >= 0 y delta_reservado > 0
    if s_n >= 0 and delta_reservado > 0:
        cand = Intervalo(s_n, fin)

        # Restricción 1 (parte B): sin solapamiento en la misma cabina (<= 3 citas en paralelo, 1 por cabina)
        for cita in citas_existentes:
            if cita.c_n == c_n and cand.se_solapa_con(cita.intervalo):
                violaciones.append(
                    f"Restricción 1 violada: solapamiento en Cabina {c_n} con la cita '{cita.id}' "
                    f"[{cita.s_n}, {cita.fin_reservado})."
                )

        # Restricción 2: exclusividad de la máquina láser (Σ m_i(n) <= 1)
        if requiere_maquina:
            for cita in citas_existentes:
                if cita.requiere_maquina and cand.se_solapa_con(cita.intervalo):
                    violaciones.append(
                        f"Restricción 2 violada: la máquina láser ya está reservada por la cita '{cita.id}' "
                        f"en Cabina {cita.c_n} [{cita.s_n}, {cita.fin_reservado})."
                    )

        # Restricción 3: sin solapamiento con bloques buffer B
        for buf in buffers:
            if cand.se_solapa_con(buf.intervalo):
                nombre_buf = f" '{buf.etiqueta}'" if buf.etiqueta else ""
                violaciones.append(
                    f"Restricción 3 violada: solapamiento con el bloque buffer{nombre_buf} "
                    f"[{buf.inicio}, {buf.fin})."
                )

    return ResultadoFactibilidad(
        factible=len(violaciones) == 0,
        violaciones=tuple(violaciones),
    )


def validar_agenda_completa(
    citas: Sequence[CitaPlaneada],
    buffers: Sequence[BloqueBuffer],
    duracion_jornada_T: int,
    cabinas_validas: Sequence[int] = CABINAS_VALIDAS,
) -> ResultadoFactibilidad:
    """Verifica que toda una agenda de citas cumpla conjuntamente las restricciones 1–5."""
    violaciones: list[str] = []
    acumuladas: list[CitaPlaneada] = []
    for cita in citas:
        res = validar_cita_factible(
            s_n=cita.s_n,
            c_n=cita.c_n,
            delta_reservado=cita.delta_reservado,
            requiere_maquina=cita.requiere_maquina,
            citas_existentes=acumuladas,
            buffers=buffers,
            duracion_jornada_T=duracion_jornada_T,
            cabinas_validas=cabinas_validas,
        )
        if not res.factible:
            for v in res.violaciones:
                violaciones.append(f"Cita '{cita.id}': {v}")
        acumuladas.append(cita)

    return ResultadoFactibilidad(
        factible=len(violaciones) == 0,
        violaciones=tuple(violaciones),
    )
