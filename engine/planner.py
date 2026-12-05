"""Heurística Constructiva de Asignación en Línea con Buffer y Recurso Compartido (SPEC.md sec. 4).

Orden determinista de selección:
1. Factibilidad en doble calendario (cabinas + máquina láser) y bloques buffer B.
2. Best-Fit: menor sobrante = (tamaño del hueco de cabina) − Δ_i.
3. Least-Loaded: menor cantidad de minutos reservados en la cabina hasta ese momento.
4. Desempate 1: inicio programado s_n más temprano.
5. Desempate 2: menor número de cabina c_n.
"""

from __future__ import annotations

from typing import Any, Sequence

from engine.blocks import calcular_bloque
from engine.calendars import (
    calcular_huecos_cabina,
    carga_por_cabina,
    maquina_libre_en,
)
from engine.models import (
    CitaPlaneada,
    FranjaCandidata,
    MotorError,
    ParametrosPlaneacion,
    ProcedimientoSpec,
    RegistroDecision,
    ResultadoPlaneacion,
    SugerenciaDia,
)


def _primer_multiplo_grilla(minimo: int, grilla_g: int) -> int:
    """Devuelve el menor múltiplo de grilla_g que sea >= minimo."""
    if minimo <= 0:
        return 0
    return ((minimo + grilla_g - 1) // grilla_g) * grilla_g


def _determinar_regla_decisoria(
    ganadora: FranjaCandidata,
    ordenadas: Sequence[FranjaCandidata],
) -> tuple[str, str]:
    """Identifica qué regla determinó la ganadora y redacta la explicación en español."""
    total = len(ordenadas)
    if total == 1:
        return (
            "Única franja factible",
            f"Solo existía 1 franja factible: Cabina {ganadora.c_n} en [{ganadora.s_n}, {ganadora.fin_reservado}) "
            f"con sobrante de {ganadora.sobrante} min.",
        )

    hueco_ganador = (ganadora.c_n, ganadora.hueco_inicio, ganadora.hueco_fin)
    empatadas_sobrante = [f for f in ordenadas if f.sobrante == ganadora.sobrante]
    huecos_en_min_sobrante = {
        (f.c_n, f.hueco_inicio, f.hueco_fin) for f in empatadas_sobrante
    }
    con_peor_sobrante = [f for f in ordenadas if f.sobrante > ganadora.sobrante]

    # Caso 1: Best-Fit seleccionó de forma única el hueco ganador (aunque dentro de ese mismo hueco
    # existan varios inicios alineados a la grilla que se resuelven eligiendo el más temprano).
    if len(huecos_en_min_sobrante) == 1 and con_peor_sobrante:
        siguiente_sobrante = con_peor_sobrante[0].sobrante
        nota_inicio = (
            f" Dentro del hueco [{ganadora.hueco_inicio}, {ganadora.hueco_fin}) se tomó el inicio más temprano (t = {ganadora.s_n} min)."
            if len(empatadas_sobrante) > 1
            else ""
        )
        return (
            "Best-Fit",
            f"Elegida por Best-Fit entre {total} franjas factibles: el hueco en Cabina {ganadora.c_n} "
            f"deja el menor sobrante ({ganadora.sobrante} min vs. {siguiente_sobrante} min del siguiente hueco).{nota_inicio}",
        )

    # Caso 2: Múltiples huecos empatan en Best-Fit -> evaluar Least-Loaded
    empatadas_carga = [
        f for f in empatadas_sobrante if f.carga_cabina == ganadora.carga_cabina
    ]
    con_mayor_carga = [
        f for f in empatadas_sobrante if f.carga_cabina > ganadora.carga_cabina
    ]
    cabinas_en_min_carga = {f.c_n for f in empatadas_carga}
    if con_mayor_carga and len(cabinas_en_min_carga) == 1:
        siguiente_carga = min(f.carga_cabina for f in con_mayor_carga)
        return (
            "Least-Loaded",
            f"Empate en Best-Fit (sobrante = {ganadora.sobrante} min) resuelto por Least-Loaded: "
            f"Cabina {ganadora.c_n} tiene menor carga acumulada ({ganadora.carga_cabina} min vs. {siguiente_carga} min).",
        )

    # Caso 3: Empate en Best-Fit y Least-Loaded -> inicio más temprano
    empatadas_inicio = [f for f in empatadas_carga if f.s_n == ganadora.s_n]
    if len(empatadas_inicio) == 1:
        return (
            "Desempate: inicio más temprano",
            f"Empate en Best-Fit (sobrante = {ganadora.sobrante} min) y Least-Loaded "
            f"(carga = {ganadora.carga_cabina} min) resuelto por el inicio más temprano (t = {ganadora.s_n} min) en Cabina {ganadora.c_n}.",
        )

    # Caso 4: Empate total en sobrante, carga e inicio -> menor número de cabina
    return (
        "Desempate: menor número de cabina",
        f"Empate total en sobrante ({ganadora.sobrante} min), carga ({ganadora.carga_cabina} min) "
        f"e inicio (t = {ganadora.s_n} min) resuelto deterministamente eligiendo Cabina {ganadora.c_n}.",
    )


def planear_solicitud(
    procedimiento: ProcedimientoSpec,
    parametros: ParametrosPlaneacion,
    citas_confirmadas: Sequence[CitaPlaneada],
    *,
    ventana_inicio: int | None = None,
    ventana_fin: int | None = None,
    num_alternativas: int = 3,
) -> ResultadoPlaneacion:
    """Ejecuta la heurística constructiva sin mutar `citas_confirmadas`.

    Parámetros:
    - ventana_inicio / ventana_fin: ventana horaria preferida opcional en minutos desde apertura.
      Filtra inicios candidatos [s, s + Δ] dentro de [ventana_inicio, ventana_fin], pero el
      sobrante de Best-Fit se calcula sobre el hueco físico real de la cabina.
    - num_alternativas: cantidad máxima de alternativas con horas de inicio distintas entre sí
      y distintas a la recomendada.
    """
    if num_alternativas < 0:
        raise MotorError("El número de alternativas no puede ser negativo.")
    if ventana_inicio is not None and ventana_inicio < 0:
        raise MotorError("El inicio de la ventana preferida no puede ser negativo.")
    if ventana_fin is not None and ventana_fin > parametros.duracion_jornada_T:
        raise MotorError("El fin de la ventana preferida no puede superar T.")
    if (
        ventana_inicio is not None
        and ventana_fin is not None
        and ventana_fin <= ventana_inicio
    ):
        raise MotorError("El fin de la ventana preferida debe ser posterior a su inicio.")

    # 1. Dimensionar bloque Δ_i
    bloque = calcular_bloque(
        procedimiento,
        k=parametros.k,
        delta=parametros.delta,
    )
    delta_res = bloque.delta_reservado

    # 2. Filtrar franjas factibles sobre doble calendario
    cargas = carga_por_cabina(citas_confirmadas, parametros.cabinas)
    candidatas: list[FranjaCandidata] = []

    lim_inf_ventana = 0 if ventana_inicio is None else ventana_inicio
    lim_sup_ventana = (
        parametros.duracion_jornada_T if ventana_fin is None else ventana_fin
    )

    for cabina_id in parametros.cabinas:
        huecos = calcular_huecos_cabina(
            citas=citas_confirmadas,
            buffers=parametros.buffers,
            duracion_jornada_T=parametros.duracion_jornada_T,
            cabina_id=cabina_id,
        )
        carga_c = cargas[cabina_id]

        for hueco in huecos:
            if hueco.duracion < delta_res:
                continue

            # Sobrante medido sobre el hueco físico real de la cabina
            sobrante_hueco = hueco.duracion - delta_res

            # Rango efectivo de inicios permitidos dentro del hueco y la ventana preferida
            inicio_min = max(hueco.inicio, lim_inf_ventana)
            fin_max = min(hueco.fin, lim_sup_ventana)
            if fin_max - inicio_min < delta_res:
                continue

            s_actual = _primer_multiplo_grilla(inicio_min, parametros.grilla_g)
            while s_actual + delta_res <= fin_max:
                if (not procedimiento.requiere_maquina) or maquina_libre_en(
                    citas_confirmadas, s_actual, s_actual + delta_res
                ):
                    candidatas.append(
                        FranjaCandidata(
                            s_n=s_actual,
                            c_n=cabina_id,
                            delta_reservado=delta_res,
                            hueco_inicio=hueco.inicio,
                            hueco_fin=hueco.fin,
                            sobrante=sobrante_hueco,
                            carga_cabina=carga_c,
                        )
                    )
                s_actual += parametros.grilla_g

    if not candidatas:
        registro_vacio = RegistroDecision(
            bloque=bloque,
            total_franjas_factibles=0,
            sobrante_elegida=None,
            carga_cabina_elegida=None,
            regla_decisoria="Sin disponibilidad",
            explicacion=(
                f"No se encontró ninguna franja factible de {delta_res} min para "
                f"'{procedimiento.nombre}' en la fecha y ventana indicadas."
            ),
        )
        return ResultadoPlaneacion(
            disponible=False,
            bloque=bloque,
            recomendada=None,
            alternativas=(),
            todas_factibles=(),
            registro_decision=registro_vacio,
        )

    # 3-5. Ordenamiento determinista: Best-Fit → Least-Loaded → inicio temprano → menor cabina
    ordenadas = tuple(sorted(candidatas, key=lambda f: f.clave_orden))
    recomendada = ordenadas[0]

    # 6. Alternativas con horas de inicio distintas entre sí y distintas a la recomendada
    alternativas: list[FranjaCandidata] = []
    inicios_usados = {recomendada.s_n}
    for cand in ordenadas[1:]:
        if len(alternativas) >= num_alternativas:
            break
        if cand.s_n not in inicios_usados:
            alternativas.append(cand)
            inicios_usados.add(cand.s_n)

    regla, explicacion = _determinar_regla_decisoria(recomendada, ordenadas)
    registro = RegistroDecision(
        bloque=bloque,
        total_franjas_factibles=len(ordenadas),
        sobrante_elegida=recomendada.sobrante,
        carga_cabina_elegida=recomendada.carga_cabina,
        regla_decisoria=regla,
        explicacion=explicacion,
    )

    return ResultadoPlaneacion(
        disponible=True,
        bloque=bloque,
        recomendada=recomendada,
        alternativas=tuple(alternativas),
        todas_factibles=ordenadas,
        registro_decision=registro,
    )


def sugerir_proximos_dias(
    procedimiento: ProcedimientoSpec,
    parametros: ParametrosPlaneacion,
    agendas_dias_posteriores: Sequence[tuple[Any, Sequence[CitaPlaneada]]],
    *,
    ventana_inicio: int | None = None,
    ventana_fin: int | None = None,
    max_sugerencias: int = 5,
) -> list[SugerenciaDia]:
    """Busca los próximos días con disponibilidad sin usar reloj del sistema ni BD.

    `agendas_dias_posteriores` es una secuencia ordenada de tuplas
    `(etiqueta_dia, citas_confirmadas_ese_dia)` suministrada por la capa de servicio.
    """
    if max_sugerencias <= 0:
        return []

    sugerencias: list[SugerenciaDia] = []
    for etiqueta_dia, citas_dia in agendas_dias_posteriores:
        res = planear_solicitud(
            procedimiento=procedimiento,
            parametros=parametros,
            citas_confirmadas=citas_dia,
            ventana_inicio=ventana_inicio,
            ventana_fin=ventana_fin,
            num_alternativas=0,
        )
        if res.disponible and res.recomendada is not None:
            sugerencias.append(
                SugerenciaDia(
                    etiqueta_dia=etiqueta_dia,
                    recomendada=res.recomendada,
                    total_franjas_factibles=res.registro_decision.total_franjas_factibles,
                )
            )
            if len(sugerencias) >= max_sugerencias:
                break
    return sugerencias
