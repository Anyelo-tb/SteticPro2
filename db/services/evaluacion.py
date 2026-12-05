"""Servicios de Evaluación de jornadas cerradas y análisis de desempeño (Fase 5).

Responsabilidades:
- Listar jornadas cerradas evaluadas y jornadas pendientes de cierre.
- Reconstruir el informe analítico completo de una jornada evaluada utilizando
  estrictamente su snapshot inmutable de parámetros y buffers.
- Descomponer Z = w₁·Z₁ + w₂·Z₂ + w₃·Z₃ en contribuciones absolutas y porcentuales.
- Evaluar desviaciones Planeado vs. Real por cita, cabina y origen de decisión
  (recomendada, alternativa, manual/override).
- Calcular serie histórica multi-jornada y análisis de sensibilidad frente a los
  pesos activos actuales (sin alterar los registros históricos persistidos).
"""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from db.database import DEFAULT_DB_PATH, get_connection
from db.services.agenda import (
    _cargar_parametros_y_buffers,
    _construir_buffers_engine,
    _validar_fecha_iso,
    formatear_fecha_col,
)
from db.services.configuracion import (
    _get_active_config_row,
    calcular_duracion_jornada,
)
from db.services.ejecucion import (
    ETIQUETAS_ESTADO_FINAL,
    _cargar_citas_con_ejecucion_conn,
)
from engine.metrics import (
    RegistroEjecucionCita,
    calcular_metricas_jornada,
)


class EvaluacionError(ValueError):
    """Error de validación o consulta en el módulo de Evaluación."""


ETIQUETAS_ORIGEN: dict[str, str] = {
    "recomendada": "Recomendada por motor",
    "alternativa": "Alternativa sugerida",
    "manual": "Manual (override)",
}


def listar_jornadas_evaluadas(
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, list[dict[str, Any]]]:
    """Devuelve jornadas reales clasificadas en `evaluadas` (cerradas) y `pendientes`."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                j.id AS jornada_id,
                j.fecha,
                j.estado,
                j.parametros_snapshot_id,
                ev.id AS evaluacion_id,
                ev.z1,
                ev.z2,
                ev.z3,
                ev.z_total,
                ev.w1_usado,
                ev.w2_usado,
                ev.w3_usado,
                ev.calculado_en,
                (
                    SELECT COUNT(*)
                    FROM cita c
                    WHERE c.jornada_id = j.id AND c.estado = 'confirmada'
                ) AS citas_confirmadas
            FROM jornada j
            LEFT JOIN evaluacion_jornada ev
                ON ev.id = (
                    SELECT ev2.id
                    FROM evaluacion_jornada ev2
                    WHERE ev2.jornada_id = j.id
                    ORDER BY ev2.id DESC
                    LIMIT 1
                )
            WHERE j.es_sintetica = 0
            ORDER BY j.fecha DESC, j.id DESC
            """
        ).fetchall()

        evaluadas: list[dict[str, Any]] = []
        pendientes: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["fecha_col"] = formatear_fecha_col(item["fecha"])
            if item["estado"] == "cerrada" and item["evaluacion_id"] is not None:
                evaluadas.append(item)
            else:
                pendientes.append(item)

        return {
            "evaluadas": evaluadas,
            "pendientes": pendientes,
        }
    finally:
        conn.close()


def _calcular_descomposicion_z(
    z1: float,
    z2: float,
    z3: float,
    z_total: float,
    w1: float,
    w2: float,
    w3: float,
) -> dict[str, float]:
    aporte_z1 = float(w1) * float(z1)
    aporte_z2 = float(w2) * float(z2)
    aporte_z3 = float(w3) * float(z3)
    denom = float(z_total)
    if denom > 1e-9:
        pct_z1 = (aporte_z1 / denom) * 100.0
        pct_z2 = (aporte_z2 / denom) * 100.0
        pct_z3 = (aporte_z3 / denom) * 100.0
    else:
        pct_z1 = 0.0
        pct_z2 = 0.0
        pct_z3 = 0.0

    return {
        "aporte_z1": aporte_z1,
        "aporte_z2": aporte_z2,
        "aporte_z3": aporte_z3,
        "pct_z1": pct_z1,
        "pct_z2": pct_z2,
        "pct_z3": pct_z3,
    }


def obtener_detalle_evaluacion(
    fecha_iso: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Construye el reporte analítico completo de una jornada cerrada y evaluada."""
    fecha_norm = _validar_fecha_iso(fecha_iso)
    conn = get_connection(db_path)
    try:
        jornada_row = conn.execute(
            "SELECT * FROM jornada WHERE fecha = ? AND es_sintetica = 0",
            (fecha_norm,),
        ).fetchone()
        if jornada_row is None:
            raise EvaluacionError(
                f"No existe una jornada registrada para {formatear_fecha_col(fecha_norm)}."
            )
        if jornada_row["estado"] != "cerrada":
            raise EvaluacionError(
                f"La jornada del {formatear_fecha_col(fecha_norm)} aún está en estado "
                f"'{jornada_row['estado']}'. Debe cerrarse en 'Ejecución del día' antes de evaluarla."
            )

        eval_row = conn.execute(
            """
            SELECT *
            FROM evaluacion_jornada
            WHERE jornada_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (jornada_row["id"],),
        ).fetchone()
        if eval_row is None:
            raise EvaluacionError(
                f"La jornada del {formatear_fecha_col(fecha_norm)} no tiene evaluación guardada."
            )

        snapshot_id = eval_row["parametros_snapshot_id"]
        params_snap, buffers_snap = _cargar_parametros_y_buffers(conn, snapshot_id)
        apertura = params_snap.get("apertura")
        cierre = params_snap.get("cierre")
        duracion_T = calcular_duracion_jornada(apertura, cierre)
        if not apertura or duracion_T is None:
            raise EvaluacionError("El snapshot de la jornada no tiene horario válido de apertura/cierre.")

        tau_snap = float(params_snap["tau"])
        citas = _cargar_citas_con_ejecucion_conn(
            conn,
            jornada_id=jornada_row["id"],
            apertura_str=apertura,
            tau=tau_snap,
        )

        registros = [
            RegistroEjecucionCita(
                cita_id=c["id"],
                procedimiento_nombre=c["procedimiento_nombre"],
                s_n=int(c["s_n"]),
                c_n=int(c["c_n"]),
                delta_reservado=int(c["delta_reservado"]),
                requiere_maquina=bool(c["requiere_maquina"]),
                estado_final=c["estado_final"],
                llegada_real=c["llegada_real"],
                inicio_real=c["inicio_real"],
                fin_real=c["fin_real"],
            )
            for c in citas
        ]

        buffers_eng = _construir_buffers_engine(buffers_snap, apertura)
        metricas_engine = calcular_metricas_jornada(
            registros,
            duracion_jornada_T=duracion_T,
            buffers=buffers_eng,
            tau=tau_snap,
            w1=float(eval_row["w1_usado"]),
            w2=float(eval_row["w2_usado"]),
            w3=float(eval_row["w3_usado"]),
        )

        # Enriquecer citas con desviaciones Planeado vs. Real
        citas_enriquecidas: list[dict[str, Any]] = []
        for c in citas:
            item = dict(c)
            item["origen_etiqueta"] = ETIQUETAS_ORIGEN.get(c["origen"], c["origen"])
            item["estado_final_etiqueta"] = ETIQUETAS_ESTADO_FINAL.get(
                c["estado_final"], c["estado_final"]
            )
            if c["duracion_real_min"] is not None:
                item["desviacion_duracion_min"] = (
                    float(c["duracion_real_min"]) - float(c["delta_reservado"])
                )
            else:
                item["desviacion_duracion_min"] = None
            citas_enriquecidas.append(item)

        # Desglose por cabina con nombres y % utilización
        cabinas_rows = conn.execute("SELECT id, nombre, colaboradora FROM cabina ORDER BY id").fetchall()
        cabinas_map = {int(r["id"]): dict(r) for r in cabinas_rows}
        detalle_cabinas: list[dict[str, Any]] = []
        for d in metricas_engine.detalle_cabinas:
            cab_info = cabinas_map.get(d.cabina_id, {"nombre": f"Cabina {d.cabina_id}", "colaboradora": None})
            utilizacion_pct = (
                (d.ocupacion_efectiva / d.tiempo_disponible) * 100.0
                if d.tiempo_disponible > 0
                else 0.0
            )
            detalle_cabinas.append(
                {
                    "cabina_id": d.cabina_id,
                    "cabina_nombre": cab_info["nombre"],
                    "colaboradora": cab_info.get("colaboradora") or "Sin asignar",
                    "citas_atendidas": d.citas_atendidas,
                    "fin_ultimo_real": d.fin_ultimo_real,
                    "tiempo_extra": d.tiempo_extra,
                    "ocupacion_efectiva": d.ocupacion_efectiva,
                    "tiempo_disponible": d.tiempo_disponible,
                    "tiempo_inactivo": d.tiempo_inactivo,
                    "utilizacion_pct": utilizacion_pct,
                }
            )

        # Resumen agrupado por origen de agendamiento (recomendada / alternativa / manual)
        resumen_origen: list[dict[str, Any]] = []
        for orig_key in ("recomendada", "alternativa", "manual"):
            grupo = [c for c in citas_enriquecidas if c["origen"] == orig_key]
            atendidas_g = [c for c in grupo if c["estado_final"] == "atendida"]
            esperas_g = [float(c["espera_min"]) for c in atendidas_g if c["espera_min"] is not None]
            desv_lleg_g = [
                float(c["retraso_llegada_min"])
                for c in grupo
                if c["retraso_llegada_min"] is not None
            ]
            desv_dur_g = [
                float(c["desviacion_duracion_min"])
                for c in atendidas_g
                if c["desviacion_duracion_min"] is not None
            ]
            resumen_origen.append(
                {
                    "origen": orig_key,
                    "origen_etiqueta": ETIQUETAS_ORIGEN[orig_key],
                    "total_citas": len(grupo),
                    "atendidas": len(atendidas_g),
                    "no_atendidas": len(grupo) - len(atendidas_g),
                    "espera_promedio_min": (sum(esperas_g) / len(esperas_g)) if esperas_g else None,
                    "desv_llegada_prom_min": (
                        (sum(desv_lleg_g) / len(desv_lleg_g)) if desv_lleg_g else None
                    ),
                    "desv_duracion_prom_min": (
                        (sum(desv_dur_g) / len(desv_dur_g)) if desv_dur_g else None
                    ),
                }
            )

        # Indicadores operativos adicionales
        total_conf = len(citas_enriquecidas)
        atendidas_tot = sum(1 for c in citas_enriquecidas if c["estado_final"] == "atendida")
        con_llegada = [c for c in citas_enriquecidas if c["retraso_llegada_min"] is not None]
        puntuales = sum(1 for c in con_llegada if not c["excede_tolerancia"])
        esperas_todas = [
            float(c["espera_min"])
            for c in citas_enriquecidas
            if c["estado_final"] == "atendida" and c["espera_min"] is not None
        ]
        retrasos_todos = [float(c["retraso_llegada_min"]) for c in con_llegada]

        resumen_operativo = {
            "total_citas_confirmadas": total_conf,
            "citas_atendidas": atendidas_tot,
            "citas_no_asistio": metricas_engine.citas_no_asistio,
            "citas_canceladas_tolerancia": metricas_engine.citas_canceladas_tolerancia,
            "citas_canceladas_previas": metricas_engine.citas_canceladas_previas,
            "tasa_asistencia_pct": (atendidas_tot / total_conf * 100.0) if total_conf > 0 else 0.0,
            "tasa_puntualidad_pct": (
                (puntuales / len(con_llegada) * 100.0) if con_llegada else 0.0
            ),
            "espera_max_min": max(esperas_todas) if esperas_todas else 0.0,
            "retraso_max_min": max(retrasos_todos) if retrasos_todos else 0.0,
        }

        z1_val = float(eval_row["z1"])
        z2_val = float(eval_row["z2"])
        z3_val = float(eval_row["z3"])
        z_tot = float(eval_row["z_total"])
        w1_u = float(eval_row["w1_usado"])
        w2_u = float(eval_row["w2_usado"])
        w3_u = float(eval_row["w3_usado"])

        descomposicion = _calcular_descomposicion_z(
            z1_val, z2_val, z3_val, z_tot, w1_u, w2_u, w3_u
        )

        # Comparativo con los pesos activos actuales (sensibilidad sin modificar BD)
        active_cfg = _get_active_config_row(conn)
        comparativo_pesos_actuales: dict[str, Any] | None = None
        if (
            active_cfg["w1"] is not None
            and active_cfg["w2"] is not None
            and active_cfg["w3"] is not None
        ):
            w1_act = float(active_cfg["w1"])
            w2_act = float(active_cfg["w2"])
            w3_act = float(active_cfg["w3"])
            difieren = (
                abs(w1_act - w1_u) > 1e-6
                or abs(w2_act - w2_u) > 1e-6
                or abs(w3_act - w3_u) > 1e-6
            )
            z_con_pesos_actuales = w1_act * z1_val + w2_act * z2_val + w3_act * z3_val
            comparativo_pesos_actuales = {
                "difieren": difieren,
                "version_activa": int(active_cfg["version"]),
                "w1_actual": w1_act,
                "w2_actual": w2_act,
                "w3_actual": w3_act,
                "z_con_pesos_actuales": z_con_pesos_actuales,
                "diferencia_z": z_con_pesos_actuales - z_tot,
            }

        advertencias = json.loads(eval_row["advertencias_json"] or "[]")

        return {
            "jornada": dict(jornada_row),
            "fecha": fecha_norm,
            "fecha_col": formatear_fecha_col(fecha_norm),
            "evaluacion": {
                "id": int(eval_row["id"]),
                "z1": z1_val,
                "z2": z2_val,
                "z3": z3_val,
                "z_total": z_tot,
                "w1_usado": w1_u,
                "w2_usado": w2_u,
                "w3_usado": w3_u,
                "calculado_en": eval_row["calculado_en"],
                "advertencias": advertencias,
            },
            "descomposicion": descomposicion,
            "snapshot": {
                "id": int(params_snap["id"]),
                "version": int(params_snap["version"]),
                "apertura": apertura,
                "cierre": cierre,
                "duracion_T": duracion_T,
                "minutos_buffer_B": metricas_engine.minutos_buffer_B,
                "tiempo_disponible_cabina": max(0, duracion_T - metricas_engine.minutos_buffer_B),
                "k": params_snap.get("k"),
                "delta": params_snap.get("delta"),
                "tau": tau_snap,
                "grilla_g": params_snap.get("grilla_g"),
                "w1": w1_u,
                "w2": w2_u,
                "w3": w3_u,
                "buffers": buffers_snap,
            },
            "comparativo_pesos_actuales": comparativo_pesos_actuales,
            "detalle_cabinas": detalle_cabinas,
            "citas": citas_enriquecidas,
            "resumen_origen": resumen_origen,
            "resumen_operativo": resumen_operativo,
        }
    finally:
        conn.close()


def obtener_serie_historica_evaluaciones(
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Devuelve la evolución cronológica de Z₁, Z₂, Z₃ y Z en todas las jornadas evaluadas."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                j.id AS jornada_id,
                j.fecha,
                ev.z1,
                ev.z2,
                ev.z3,
                ev.z_total,
                ev.w1_usado,
                ev.w2_usado,
                ev.w3_usado,
                ev.calculado_en,
                (
                    SELECT COUNT(*)
                    FROM cita c
                    WHERE c.jornada_id = j.id AND c.estado = 'confirmada'
                ) AS citas_confirmadas,
                (
                    SELECT COUNT(*)
                    FROM cita c
                    JOIN ejecucion ej ON ej.cita_id = c.id
                    WHERE c.jornada_id = j.id
                      AND c.estado = 'confirmada'
                      AND ej.estado_final = 'atendida'
                ) AS citas_atendidas
            FROM jornada j
            JOIN evaluacion_jornada ev
                ON ev.id = (
                    SELECT ev2.id
                    FROM evaluacion_jornada ev2
                    WHERE ev2.jornada_id = j.id
                    ORDER BY ev2.id DESC
                    LIMIT 1
                )
            WHERE j.es_sintetica = 0 AND j.estado = 'cerrada'
            ORDER BY j.fecha ASC, j.id ASC
            """
        ).fetchall()

        serie: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["fecha_col"] = formatear_fecha_col(item["fecha"])
            tot = int(item["citas_confirmadas"] or 0)
            ate = int(item["citas_atendidas"] or 0)
            item["tasa_asistencia_pct"] = (ate / tot * 100.0) if tot > 0 else 0.0
            serie.append(item)

        if serie:
            n = len(serie)
            promedios = {
                "total_jornadas": n,
                "z1_promedio": sum(float(x["z1"]) for x in serie) / n,
                "z2_promedio": sum(float(x["z2"]) for x in serie) / n,
                "z3_promedio": sum(float(x["z3"]) for x in serie) / n,
                "z_total_promedio": sum(float(x["z_total"]) for x in serie) / n,
                "mejor_z": min(float(x["z_total"]) for x in serie),
                "peor_z": max(float(x["z_total"]) for x in serie),
            }
        else:
            promedios = {
                "total_jornadas": 0,
                "z1_promedio": 0.0,
                "z2_promedio": 0.0,
                "z3_promedio": 0.0,
                "z_total_promedio": 0.0,
                "mejor_z": 0.0,
                "peor_z": 0.0,
            }

        return {
            "serie": serie,
            "promedios": promedios,
        }
    finally:
        conn.close()
