"""Servicios de Ejecución real del día y cierre de jornada (Fase 4).

Responsabilidades:
- Registrar llegada_real (a_n), inicio_real (I_n), fin_real (F_n) y estado_final de cada cita
  confirmada (sin cabina_real).
- Transicionar el estado de la jornada: abierta -> en_ejecucion -> cerrada.
- Precargar tiempos planeados como base rápida cuando el día transcurrió según lo programado.
- Previsualizar y cerrar la jornada calculando Z₁, Z₂, Z₃ y Z con el snapshot congelado
  de parámetros y persistiendo el resultado en `evaluacion_jornada`.
"""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from db.database import DEFAULT_DB_PATH, get_connection, now_bogota_iso
from db.services.agenda import (
    AgendaError,
    _cargar_parametros_y_buffers,
    _construir_buffers_engine,
    _validar_fecha_iso,
    formatear_fecha_col,
    minutos_a_hhmm,
    obtener_contexto_jornada,
)
from db.services.configuracion import (
    ConfiguracionError,
    calcular_duracion_jornada,
    minutos_desde_apertura,
)
from engine.metrics import (
    ESTADOS_FINALES_VALIDOS,
    RegistroEjecucionCita,
    ResultadoMetricasJornada,
    calcular_metricas_jornada,
)
from engine.models import MotorError


class EjecucionError(ValueError):
    """Error de validación o regla de negocio en Ejecución y cierre de jornada."""


ETIQUETAS_ESTADO_FINAL: dict[str, str] = {
    "atendida": "Atendida",
    "no_asistio": "No asistió",
    "cancelada_tolerancia": "Cancelada por tolerancia (> τ)",
    "cancelada_previa": "Cancelada previamente",
}


def minutos_float_a_hhmm(minutos_desde_ap: float | None, apertura_str: str) -> str | None:
    """Convierte minutos (enteros o decimales redondeados al minuto) a HH:mm."""
    if minutos_desde_ap is None:
        return None
    try:
        return minutos_a_hhmm(int(round(float(minutos_desde_ap))), apertura_str)
    except AgendaError as exc:
        raise EjecucionError(str(exc)) from exc


def _parse_hhmm_opcional(
    hora_hhmm: str | None,
    apertura_str: str,
    nombre_campo: str,
) -> float | None:
    if hora_hhmm is None or not str(hora_hhmm).strip():
        return None
    try:
        minutos = minutos_desde_apertura(str(hora_hhmm).strip(), apertura_str)
    except ConfiguracionError as exc:
        raise EjecucionError(f"Hora inválida en {nombre_campo}: {exc}") from exc
    if minutos < 0:
        raise EjecucionError(
            f"La hora de {nombre_campo} ({hora_hhmm}) no puede ser anterior a la apertura ({apertura_str})."
        )
    return float(minutos)


def _cargar_citas_con_ejecucion_conn(
    conn: sqlite3.Connection,
    jornada_id: int,
    apertura_str: str,
    tau: float | None,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            ci.id,
            ci.jornada_id,
            ci.cliente_id,
            cl.nombre AS cliente_nombre,
            cl.telefono AS cliente_telefono,
            ci.procedimiento_id,
            p.nombre AS procedimiento_nombre,
            p.categoria AS procedimiento_categoria,
            p.requiere_maquina,
            ci.s_n,
            ci.c_n,
            cab.nombre AS cabina_nombre,
            cab.colaboradora AS cabina_colaboradora,
            ci.delta_reservado,
            ci.delta_exacto,
            ci.origen,
            ej.id AS ejecucion_id,
            ej.llegada_real,
            ej.inicio_real,
            ej.fin_real,
            ej.estado_final,
            ej.notas
        FROM cita ci
        JOIN cliente cl ON cl.id = ci.cliente_id
        JOIN procedimiento p ON p.id = ci.procedimiento_id
        JOIN cabina cab ON cab.id = ci.c_n
        LEFT JOIN ejecucion ej ON ej.cita_id = ci.id
        WHERE ci.jornada_id = ? AND ci.estado = 'confirmada'
        ORDER BY ci.s_n, ci.c_n, ci.id
        """,
        (jornada_id,),
    ).fetchall()

    resultado: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["requiere_maquina"] = bool(item["requiere_maquina"])
        item["fin_reservado"] = item["s_n"] + item["delta_reservado"]
        item["hora_planeada_inicio"] = minutos_a_hhmm(item["s_n"], apertura_str)
        item["hora_planeada_fin"] = minutos_a_hhmm(item["fin_reservado"], apertura_str)

        llegada = item["llegada_real"]
        inicio = item["inicio_real"]
        fin = item["fin_real"]

        item["llegada_real_hhmm"] = minutos_float_a_hhmm(llegada, apertura_str)
        item["inicio_real_hhmm"] = minutos_float_a_hhmm(inicio, apertura_str)
        item["fin_real_hhmm"] = minutos_float_a_hhmm(fin, apertura_str)

        if llegada is not None:
            retraso = float(llegada) - float(item["s_n"])
            item["retraso_llegada_min"] = retraso
            item["excede_tolerancia"] = (tau is not None) and (retraso > float(tau))
        else:
            item["retraso_llegada_min"] = None
            item["excede_tolerancia"] = False

        if llegada is not None and inicio is not None:
            item["espera_min"] = max(0.0, float(inicio) - float(llegada))
        else:
            item["espera_min"] = None

        if inicio is not None and fin is not None:
            item["duracion_real_min"] = float(fin) - float(inicio)
        else:
            item["duracion_real_min"] = None

        resultado.append(item)
    return resultado


def obtener_panel_ejecucion(
    fecha_iso: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Devuelve toda la información necesaria para la pantalla de Ejecución del día."""
    fecha_norm = _validar_fecha_iso(fecha_iso)
    ctx = obtener_contexto_jornada(fecha_norm, db_path)
    jornada = ctx["jornada"]
    params = ctx["parametros"]
    apertura = params.get("apertura")
    tau = params.get("tau")

    if jornada is None or not apertura:
        return {
            **ctx,
            "citas": [],
            "evaluacion_guardada": None,
            "resumen": {
                "total_confirmadas": 0,
                "registradas": 0,
                "pendientes_registro": 0,
                "atendidas": 0,
                "no_asistio": 0,
                "cancelada_tolerancia": 0,
                "cancelada_previa": 0,
                "puede_cerrar": False,
                "motivo_no_cierre": "No hay citas agendadas para esta fecha.",
            },
        }

    conn = get_connection(db_path)
    try:
        citas = _cargar_citas_con_ejecucion_conn(
            conn,
            jornada_id=jornada["id"],
            apertura_str=apertura,
            tau=None if tau is None else float(tau),
        )
        eval_row = conn.execute(
            """
            SELECT *
            FROM evaluacion_jornada
            WHERE jornada_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (jornada["id"],),
        ).fetchone()
        evaluacion_guardada = None
        if eval_row is not None:
            evaluacion_guardada = dict(eval_row)
            evaluacion_guardada["advertencias"] = json.loads(
                evaluacion_guardada.get("advertencias_json") or "[]"
            )
    finally:
        conn.close()

    total = len(citas)
    registradas = sum(1 for c in citas if c["estado_final"] is not None)
    pendientes = total - registradas
    atendidas = sum(1 for c in citas if c["estado_final"] == "atendida")
    no_asistio = sum(1 for c in citas if c["estado_final"] == "no_asistio")
    canc_tol = sum(1 for c in citas if c["estado_final"] == "cancelada_tolerancia")
    canc_prev = sum(1 for c in citas if c["estado_final"] == "cancelada_previa")

    puede_cerrar = True
    motivo_no_cierre = ""
    if jornada["estado"] == "cerrada":
        puede_cerrar = False
        motivo_no_cierre = "La jornada ya se encuentra cerrada."
    elif total == 0:
        puede_cerrar = False
        motivo_no_cierre = "No hay citas confirmadas en esta jornada."
    elif pendientes > 0:
        puede_cerrar = False
        motivo_no_cierre = f"Faltan {pendientes} cita(s) por registrar su resultado real."
    elif any(params.get(campo) is None for campo in ("tau", "w1", "w2", "w3")):
        puede_cerrar = False
        motivo_no_cierre = (
            "El snapshot de parámetros de esta jornada no tiene definidos τ y/o los pesos w₁, w₂, w₃."
        )

    return {
        **ctx,
        "citas": citas,
        "evaluacion_guardada": evaluacion_guardada,
        "resumen": {
            "total_confirmadas": total,
            "registradas": registradas,
            "pendientes_registro": pendientes,
            "atendidas": atendidas,
            "no_asistio": no_asistio,
            "cancelada_tolerancia": canc_tol,
            "cancelada_previa": canc_prev,
            "puede_cerrar": puede_cerrar,
            "motivo_no_cierre": motivo_no_cierre,
        },
    }


def guardar_ejecucion_cita(
    *,
    cita_id: int,
    estado_final: str,
    llegada_hhmm: str | None = None,
    inicio_hhmm: str | None = None,
    fin_hhmm: str | None = None,
    notas: str | None = None,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Registra o actualiza los tiempos reales y estado final de una cita confirmada."""
    if estado_final not in ESTADOS_FINALES_VALIDOS:
        raise EjecucionError(
            f"Estado final inválido '{estado_final}'. Valores permitidos: {ESTADOS_FINALES_VALIDOS}."
        )

    conn = get_connection(db_path)
    try:
        cita_row = conn.execute(
            """
            SELECT ci.*, j.estado AS jornada_estado, j.fecha AS jornada_fecha,
                   j.parametros_snapshot_id, p.nombre AS procedimiento_nombre,
                   p.requiere_maquina
            FROM cita ci
            JOIN jornada j ON j.id = ci.jornada_id
            JOIN procedimiento p ON p.id = ci.procedimiento_id
            WHERE ci.id = ?
            """,
            (cita_id,),
        ).fetchone()
        if cita_row is None:
            raise EjecucionError(f"No existe la cita #{cita_id}.")
        if cita_row["jornada_estado"] == "cerrada":
            raise EjecucionError("La jornada está cerrada; no se pueden editar registros de ejecución.")
        if cita_row["estado"] != "confirmada":
            raise EjecucionError(
                "Solo se puede registrar ejecución sobre citas en estado 'confirmada'."
            )

        params, _ = _cargar_parametros_y_buffers(conn, cita_row["parametros_snapshot_id"])
        apertura = params.get("apertura")
        if not apertura:
            raise EjecucionError("Falta la hora de apertura en el snapshot de la jornada.")

        llegada_min = _parse_hhmm_opcional(llegada_hhmm, apertura, "llegada real (a_n)")
        inicio_min = _parse_hhmm_opcional(inicio_hhmm, apertura, "inicio real (I_n)")
        fin_min = _parse_hhmm_opcional(fin_hhmm, apertura, "fin real (F_n)")

        if estado_final != "atendida":
            # Si no fue atendida, no tiene intervalo efectivo de atención
            inicio_min = None
            fin_min = None

        # Validar reglas matemáticas del registro mediante RegistroEjecucionCita
        try:
            RegistroEjecucionCita(
                cita_id=cita_id,
                procedimiento_nombre=cita_row["procedimiento_nombre"],
                s_n=int(cita_row["s_n"]),
                c_n=int(cita_row["c_n"]),
                delta_reservado=int(cita_row["delta_reservado"]),
                requiere_maquina=bool(cita_row["requiere_maquina"]),
                estado_final=estado_final,
                llegada_real=llegada_min,
                inicio_real=inicio_min,
                fin_real=fin_min,
            )
        except MotorError as exc:
            raise EjecucionError(str(exc)) from exc

        notas_limpias = str(notas).strip() if notas and str(notas).strip() else None

        conn.execute(
            """
            INSERT INTO ejecucion (cita_id, llegada_real, inicio_real, fin_real, estado_final, notas)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(cita_id) DO UPDATE SET
                llegada_real = excluded.llegada_real,
                inicio_real = excluded.inicio_real,
                fin_real = excluded.fin_real,
                estado_final = excluded.estado_final,
                notas = excluded.notas
            """,
            (cita_id, llegada_min, inicio_min, fin_min, estado_final, notas_limpias),
        )

        if cita_row["jornada_estado"] == "abierta":
            conn.execute(
                "UPDATE jornada SET estado = 'en_ejecucion' WHERE id = ?",
                (cita_row["jornada_id"],),
            )

        conn.commit()
    finally:
        conn.close()

    return obtener_panel_ejecucion(cita_row["jornada_fecha"], db_path)


def precargar_ejecucion_segun_plan(
    fecha_iso: str,
    *,
    solo_pendientes: bool = True,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> int:
    """Completa citas confirmadas usando sus horarios planeados (a_n = s_n, I_n = s_n, F_n = s_n + Δ).

    Devuelve la cantidad de citas actualizadas.
    """
    fecha_norm = _validar_fecha_iso(fecha_iso)
    conn = get_connection(db_path)
    try:
        jornada = conn.execute(
            "SELECT * FROM jornada WHERE fecha = ? AND es_sintetica = 0",
            (fecha_norm,),
        ).fetchone()
        if jornada is None:
            raise EjecucionError(
                f"No existe una jornada con citas para la fecha {formatear_fecha_col(fecha_norm)}."
            )
        if jornada["estado"] == "cerrada":
            raise EjecucionError("La jornada está cerrada; no se puede precargar ejecución.")

        rows = conn.execute(
            """
            SELECT ci.id, ci.s_n, ci.delta_reservado, ej.estado_final
            FROM cita ci
            LEFT JOIN ejecucion ej ON ej.cita_id = ci.id
            WHERE ci.jornada_id = ? AND ci.estado = 'confirmada'
            ORDER BY ci.s_n, ci.c_n, ci.id
            """,
            (jornada["id"],),
        ).fetchall()

        if not rows:
            raise EjecucionError("No hay citas confirmadas para precargar en esta jornada.")

        actualizadas = 0
        for r in rows:
            if solo_pendientes and r["estado_final"] is not None:
                continue
            s_n = float(r["s_n"])
            fin_plan = float(r["s_n"] + r["delta_reservado"])
            conn.execute(
                """
                INSERT INTO ejecucion (cita_id, llegada_real, inicio_real, fin_real, estado_final, notas)
                VALUES (?, ?, ?, ?, 'atendida', NULL)
                ON CONFLICT(cita_id) DO UPDATE SET
                    llegada_real = excluded.llegada_real,
                    inicio_real = excluded.inicio_real,
                    fin_real = excluded.fin_real,
                    estado_final = 'atendida'
                """,
                (r["id"], s_n, s_n, fin_plan),
            )
            actualizadas += 1

        if actualizadas > 0 and jornada["estado"] == "abierta":
            conn.execute(
                "UPDATE jornada SET estado = 'en_ejecucion' WHERE id = ?",
                (jornada["id"],),
            )

        conn.commit()
        return actualizadas
    finally:
        conn.close()


def _construir_metricas_desde_conn(
    conn: sqlite3.Connection,
    jornada: sqlite3.Row,
) -> tuple[ResultadoMetricasJornada, dict[str, Any]]:
    params, buffers_bd = _cargar_parametros_y_buffers(conn, jornada["parametros_snapshot_id"])
    apertura = params.get("apertura")
    cierre = params.get("cierre")
    duracion_T = calcular_duracion_jornada(apertura, cierre)
    if duracion_T is None:
        raise EjecucionError("El snapshot de la jornada no tiene horario de apertura/cierre.")

    for campo in ("tau", "w1", "w2", "w3"):
        if params.get(campo) is None:
            raise EjecucionError(
                f"Falta definir '{campo}' en el snapshot de parámetros de esta jornada."
            )

    citas = _cargar_citas_con_ejecucion_conn(
        conn,
        jornada_id=jornada["id"],
        apertura_str=apertura,
        tau=float(params["tau"]),
    )
    if not citas:
        raise EjecucionError("No hay citas confirmadas en esta jornada para evaluar.")

    pendientes = [c for c in citas if c["estado_final"] is None]
    if pendientes:
        raise EjecucionError(
            f"Aún hay {len(pendientes)} cita(s) confirmada(s) sin estado final registrado."
        )

    registros: list[RegistroEjecucionCita] = []
    for c in citas:
        registros.append(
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
        )

    buffers_eng = _construir_buffers_engine(buffers_bd, apertura)
    try:
        res = calcular_metricas_jornada(
            registros,
            duracion_jornada_T=duracion_T,
            buffers=buffers_eng,
            tau=float(params["tau"]),
            w1=float(params["w1"]),
            w2=float(params["w2"]),
            w3=float(params["w3"]),
        )
    except MotorError as exc:
        raise EjecucionError(str(exc)) from exc

    return res, params


def previsualizar_cierre_jornada(
    fecha_iso: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> ResultadoMetricasJornada:
    """Calcula Z₁, Z₂, Z₃ y Z sin cerrar todavía la jornada."""
    fecha_norm = _validar_fecha_iso(fecha_iso)
    conn = get_connection(db_path)
    try:
        jornada = conn.execute(
            "SELECT * FROM jornada WHERE fecha = ? AND es_sintetica = 0",
            (fecha_norm,),
        ).fetchone()
        if jornada is None:
            raise EjecucionError(
                f"No existe una jornada registrada para {formatear_fecha_col(fecha_norm)}."
            )
        res, _ = _construir_metricas_desde_conn(conn, jornada)
        return res
    finally:
        conn.close()


def cerrar_jornada(
    fecha_iso: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Cierra definitivamente la jornada, calcula Z₁, Z₂, Z₃, Z y guarda en `evaluacion_jornada`."""
    fecha_norm = _validar_fecha_iso(fecha_iso)
    conn = get_connection(db_path)
    try:
        jornada = conn.execute(
            "SELECT * FROM jornada WHERE fecha = ? AND es_sintetica = 0",
            (fecha_norm,),
        ).fetchone()
        if jornada is None:
            raise EjecucionError(
                f"No existe una jornada registrada para {formatear_fecha_col(fecha_norm)}."
            )
        if jornada["estado"] == "cerrada":
            raise EjecucionError("La jornada ya se encuentra cerrada.")

        res, params = _construir_metricas_desde_conn(conn, jornada)

        conn.execute(
            "DELETE FROM evaluacion_jornada WHERE jornada_id = ?",
            (jornada["id"],),
        )
        conn.execute(
            """
            INSERT INTO evaluacion_jornada (
                jornada_id, z1, z2, z3, z_total,
                w1_usado, w2_usado, w3_usado,
                parametros_snapshot_id, advertencias_json, calculado_en
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                jornada["id"],
                res.z1_espera_promedio,
                res.z2_extra_promedio,
                res.z3_inactivo_promedio,
                res.z_total,
                res.w1,
                res.w2,
                res.w3,
                params["id"],
                json.dumps(list(res.advertencias), ensure_ascii=False),
                now_bogota_iso(),
            ),
        )
        conn.execute(
            "UPDATE jornada SET estado = 'cerrada' WHERE id = ?",
            (jornada["id"],),
        )
        conn.commit()

        return {
            "jornada_id": jornada["id"],
            "fecha": fecha_norm,
            "estado": "cerrada",
            "metricas": res.a_dict(),
        }
    finally:
        conn.close()
