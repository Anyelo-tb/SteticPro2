"""Servicios de Simulación Monte Carlo y persistencia en `corrida_simulacion` (Fase 6).

Conecta la base de datos SQLite con el motor puro `engine/simulator.py`:
- Lista jornadas reales disponibles para simular (cerradas con Z_real y abiertas/en ejecución).
- Reconstruye `SolicitudSimulacion` y `ParametrosSimulacion` desde el snapshot congelado
  de cada jornada, usando `n_replicas`, `seed` y umbrales percentilares explícitos.
- Persiste el resumen reproducible de cada corrida en `corrida_simulacion`.
"""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from db.database import DEFAULT_DB_PATH, get_connection, now_bogota_iso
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
from engine.models import MotorError, ProcedimientoSpec
from engine.simulator import (
    ParametrosSimulacion,
    ResultadoSimulacionJornada,
    SolicitudSimulacion,
    simular_jornada_monte_carlo,
)


class SimulacionError(ValueError):
    """Error de validación o ejecución en el módulo de Simulación."""


def listar_jornadas_para_simulacion(
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    """Lista jornadas reales que tienen al menos una cita confirmada."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                j.id AS jornada_id,
                j.fecha,
                j.estado,
                j.parametros_snapshot_id,
                (
                    SELECT COUNT(*)
                    FROM cita c
                    WHERE c.jornada_id = j.id AND c.estado = 'confirmada'
                ) AS citas_confirmadas,
                (
                    SELECT ev.z_total
                    FROM evaluacion_jornada ev
                    WHERE ev.jornada_id = j.id
                    ORDER BY ev.id DESC
                    LIMIT 1
                ) AS z_real_observado,
                (
                    SELECT COUNT(*)
                    FROM corrida_simulacion cs
                    WHERE cs.jornada_id = j.id
                ) AS corridas_previas
            FROM jornada j
            WHERE j.es_sintetica = 0
            ORDER BY
                CASE j.estado WHEN 'cerrada' THEN 0 WHEN 'en_ejecucion' THEN 1 ELSE 2 END,
                j.fecha DESC,
                j.id DESC
            """
        ).fetchall()

        resultado: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            if int(item["citas_confirmadas"] or 0) <= 0:
                continue
            item["fecha_col"] = formatear_fecha_col(item["fecha"])
            resultado.append(item)
        return resultado
    finally:
        conn.close()


def _reconstruir_procedimientos_jornada(
    conn: sqlite3.Connection,
    jornada_row: sqlite3.Row,
) -> dict[int, ProcedimientoSpec]:
    """Construye ProcedimientoSpec usando el snapshot JSON congelado de la jornada si existe."""
    procs_map: dict[int, ProcedimientoSpec] = {}

    snap_json = jornada_row["procedimientos_snapshot_json"]
    if snap_json:
        try:
            lista_snap = json.loads(snap_json)
            for p in lista_snap:
                pid = int(p["id"])
                if p.get("mu") is not None and p.get("sigma") is not None and p.get("rho") is not None:
                    procs_map[pid] = ProcedimientoSpec(
                        id=pid,
                        nombre=str(p["nombre"]),
                        mu=float(p["mu"]),
                        sigma=float(p["sigma"]),
                        rho=float(p["rho"]),
                        requiere_maquina=bool(p["requiere_maquina"]),
                    )
        except (ValueError, KeyError, TypeError):
            procs_map = {}

    # Completar desde la tabla procedimiento si alguna cita referenciara uno no presente en snapshot
    rows_p = conn.execute("SELECT * FROM procedimiento").fetchall()
    for r in rows_p:
        pid = int(r["id"])
        if pid not in procs_map and r["mu"] is not None and r["sigma"] is not None and r["rho"] is not None:
            procs_map[pid] = ProcedimientoSpec(
                id=pid,
                nombre=str(r["nombre"]),
                mu=float(r["mu"]),
                sigma=float(r["sigma"]),
                rho=float(r["rho"]),
                requiere_maquina=bool(r["requiere_maquina"]),
            )

    return procs_map


def ejecutar_simulacion_jornada(
    fecha_iso: str,
    *,
    n_replicas: int | None = None,
    seed: int | None = None,
    umbral_muy_favorable: float | None = None,
    umbral_favorable: float | None = None,
    umbral_similar: float | None = None,
    persistir: bool = True,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Ejecuta la simulación Monte Carlo determinista para una jornada y guarda el resumen."""
    fecha_norm = _validar_fecha_iso(fecha_iso)
    conn = get_connection(db_path)
    try:
        jornada_row = conn.execute(
            "SELECT * FROM jornada WHERE fecha = ? AND es_sintetica = 0",
            (fecha_norm,),
        ).fetchone()
        if jornada_row is None:
            raise SimulacionError(
                f"No existe una jornada registrada para {formatear_fecha_col(fecha_norm)}."
            )

        active_cfg = _get_active_config_row(conn)
        snap_id = jornada_row["parametros_snapshot_id"] or active_cfg["id"]
        params_snap, buffers_snap = _cargar_parametros_y_buffers(conn, snap_id)

        apertura = params_snap.get("apertura")
        cierre = params_snap.get("cierre")
        duracion_T = calcular_duracion_jornada(apertura, cierre)
        if not apertura or duracion_T is None:
            raise SimulacionError("La jornada no tiene un horario válido de apertura y cierre.")

        # Resolver parámetros de simulación desde argumentos explícitos o configuración activa
        n_rep_final = n_replicas if n_replicas is not None else active_cfg["n_replicas"]
        seed_final = seed if seed is not None else active_cfg["seed"]
        u_mf_final = (
            umbral_muy_favorable
            if umbral_muy_favorable is not None
            else active_cfg["umbral_muy_favorable"]
        )
        u_fav_final = (
            umbral_favorable
            if umbral_favorable is not None
            else active_cfg["umbral_favorable"]
        )
        u_sim_final = (
            umbral_similar
            if umbral_similar is not None
            else active_cfg["umbral_similar"]
        )

        faltantes: list[str] = []
        if n_rep_final is None:
            faltantes.append("Número de réplicas (N)")
        if seed_final is None:
            faltantes.append("Semilla determinista (seed)")
        if u_mf_final is None:
            faltantes.append("Umbral percentilar 'muy favorable'")
        if u_fav_final is None:
            faltantes.append("Umbral percentilar 'favorable'")
        if u_sim_final is None:
            faltantes.append("Umbral percentilar 'similar'")
        if params_snap.get("k") is None:
            faltantes.append("Factor de seguridad (k)")
        if params_snap.get("tau") is None:
            faltantes.append("Tolerancia de retraso (τ)")
        if params_snap.get("grilla_g") is None:
            faltantes.append("Grilla de inicio (g)")
        if (
            params_snap.get("w1") is None
            or params_snap.get("w2") is None
            or params_snap.get("w3") is None
        ):
            faltantes.append("Pesos de función objetivo (w1, w2, w3)")

        if faltantes:
            raise SimulacionError(
                "Faltan parámetros requeridos para ejecutar la simulación: "
                + ", ".join(faltantes)
                + "."
            )

        citas_rows = conn.execute(
            """
            SELECT c.*, cl.nombre AS cliente_nombre
            FROM cita c
            JOIN cliente cl ON cl.id = c.cliente_id
            WHERE c.jornada_id = ? AND c.estado = 'confirmada'
            ORDER BY c.s_n ASC, c.c_n ASC, c.id ASC
            """,
            (jornada_row["id"],),
        ).fetchall()
        if not citas_rows:
            raise SimulacionError(
                f"La jornada del {formatear_fecha_col(fecha_norm)} no tiene citas confirmadas."
            )

        procs_map = _reconstruir_procedimientos_jornada(conn, jornada_row)
        solicitudes: list[SolicitudSimulacion] = []
        for idx, cr in enumerate(citas_rows):
            pid = int(cr["procedimiento_id"])
            if pid not in procs_map:
                raise SimulacionError(
                    f"El procedimiento ID={pid} de la cita #{cr['id']} no tiene μ, σ y ρ completos."
                )
            solicitudes.append(
                SolicitudSimulacion(
                    cita_id=int(cr["id"]),
                    procedimiento=procs_map[pid],
                    s_n_real=int(cr["s_n"]),
                    c_n_real=int(cr["c_n"]),
                    delta_reservado_real=int(cr["delta_reservado"]),
                    orden_creacion=idx,
                )
            )

        eval_row = conn.execute(
            """
            SELECT z_total
            FROM evaluacion_jornada
            WHERE jornada_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (jornada_row["id"],),
        ).fetchone()
        z_real = float(eval_row["z_total"]) if eval_row is not None else None

        buffers_eng = _construir_buffers_engine(buffers_snap, apertura)
        try:
            params_sim = ParametrosSimulacion(
                duracion_jornada_T=duracion_T,
                k=float(params_snap["k"]),
                delta=float(params_snap["delta"]) if params_snap.get("delta") is not None else None,
                tau=float(params_snap["tau"]),
                grilla_g=int(params_snap["grilla_g"]),
                w1=float(params_snap["w1"]),
                w2=float(params_snap["w2"]),
                w3=float(params_snap["w3"]),
                n_replicas=int(n_rep_final),
                seed=int(seed_final),
                umbral_muy_favorable=float(u_mf_final),
                umbral_favorable=float(u_fav_final),
                umbral_similar=float(u_sim_final),
                buffers=buffers_eng,
            )
            resultado_motor: ResultadoSimulacionJornada = simular_jornada_monte_carlo(
                solicitudes,
                params_sim,
                z_real_observado=z_real,
            )
        except MotorError as exc:
            raise SimulacionError(str(exc)) from exc

        corrida_id: int | None = None
        creado_en = now_bogota_iso()
        if persistir:
            resumen_dict = resultado_motor.a_dict_resumen()
            estrategias_dict = [e.a_dict_resumen() for e in resultado_motor.estrategias]
            cur = conn.execute(
                """
                INSERT INTO corrida_simulacion (
                    jornada_id,
                    seed,
                    n_replicas,
                    estrategias_json,
                    resultados_resumen_json,
                    creado_en
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    jornada_row["id"],
                    params_sim.seed,
                    params_sim.n_replicas,
                    json.dumps(estrategias_dict, ensure_ascii=False),
                    json.dumps(resumen_dict, ensure_ascii=False),
                    creado_en,
                ),
            )
            conn.commit()
            corrida_id = int(cur.lastrowid)

        return {
            "corrida_id": corrida_id,
            "jornada_id": int(jornada_row["id"]),
            "fecha": fecha_norm,
            "fecha_col": formatear_fecha_col(fecha_norm),
            "estado_jornada": jornada_row["estado"],
            "apertura": apertura,
            "cierre": cierre,
            "duracion_T": duracion_T,
            "creado_en": creado_en,
            "parametros_usados": {
                "n_replicas": params_sim.n_replicas,
                "seed": params_sim.seed,
                "umbral_muy_favorable": params_sim.umbral_muy_favorable,
                "umbral_favorable": params_sim.umbral_favorable,
                "umbral_similar": params_sim.umbral_similar,
                "w1": params_sim.w1,
                "w2": params_sim.w2,
                "w3": params_sim.w3,
                "tau": params_sim.tau,
            },
            "resultado": resultado_motor,
        }
    finally:
        conn.close()


def listar_corridas_simulacion(
    fecha_iso: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    """Devuelve el historial de corridas Monte Carlo persistidas para una jornada."""
    fecha_norm = _validar_fecha_iso(fecha_iso)
    conn = get_connection(db_path)
    try:
        jornada_row = conn.execute(
            "SELECT id FROM jornada WHERE fecha = ? AND es_sintetica = 0",
            (fecha_norm,),
        ).fetchone()
        if jornada_row is None:
            return []

        rows = conn.execute(
            """
            SELECT *
            FROM corrida_simulacion
            WHERE jornada_id = ?
            ORDER BY id DESC
            """,
            (jornada_row["id"],),
        ).fetchall()

        salida: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["resumen"] = json.loads(r["resultados_resumen_json"] or "{}")
            item["estrategias"] = json.loads(r["estrategias_json"] or "[]")
            salida.append(item)
        return salida
    finally:
        conn.close()
