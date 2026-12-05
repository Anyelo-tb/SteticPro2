"""Servicios de Agenda, Clientes, Jornadas y confirmación de citas (Fase 3).

Conecta la capa SQLite con el motor puro (`engine/`) respetando:
- Congelamiento de snapshot de parámetros y procedimientos al crear la jornada.
- Revalidación estricta de restricciones 1–5 antes de insertar cualquier cita
  (recomendada, alternativa o manual/override).
- Cancelación lógica (conserva historial) y sugerencia de próximos días cuando no hay cupo.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
from typing import Any

from db.database import DEFAULT_DB_PATH, get_connection, now_bogota_iso
from db.services.configuracion import (
    calcular_duracion_jornada,
    evaluar_completitud,
    minutos_desde_apertura,
    parse_hora_a_minutos,
)
from engine.blocks import calcular_bloque
from engine.calendars import validar_cita_factible
from engine.models import (
    BloqueBuffer,
    CalculoBloque,
    CitaPlaneada,
    FranjaCandidata,
    MotorError,
    ParametrosPlaneacion,
    ProcedimientoSpec,
    ResultadoFactibilidad,
    ResultadoPlaneacion,
    SugerenciaDia,
)
from engine.planner import planear_solicitud, sugerir_proximos_dias


class AgendaError(ValueError):
    """Error de validación o regla de negocio en el módulo de Agenda."""


# ---------------------------------------------------------------------------
# Utilidades de formato de fecha y hora
# ---------------------------------------------------------------------------


def minutos_a_hhmm(minutos_desde_ap: int, apertura_str: str) -> str:
    """Convierte minutos desde la apertura (t >= 0) a hora reloj HH:mm."""
    base = parse_hora_a_minutos(apertura_str, "apertura")
    total = base + int(minutos_desde_ap)
    if total < 0 or total >= 24 * 60:
        raise AgendaError(
            f"El minuto resultante ({total}) queda fuera del rango horario 00:00–23:59."
        )
    horas, minutos = divmod(total, 60)
    return f"{horas:02d}:{minutos:02d}"


def formatear_rango_hhmm(inicio_min: int, fin_min: int, apertura_str: str) -> str:
    """Formatea un intervalo [inicio_min, fin_min) como 'HH:mm – HH:mm'."""
    return f"{minutos_a_hhmm(inicio_min, apertura_str)} – {minutos_a_hhmm(fin_min, apertura_str)}"


def formatear_fecha_col(fecha_iso: str) -> str:
    """Convierte 'YYYY-MM-DD' a formato colombiano 'DD/MM/AAAA'."""
    d = date.fromisoformat(fecha_iso)
    return d.strftime("%d/%m/%Y")


def _validar_fecha_iso(fecha_iso: str) -> str:
    try:
        return date.fromisoformat(str(fecha_iso).strip()).isoformat()
    except ValueError as exc:
        raise AgendaError("La fecha debe tener formato ISO válido YYYY-MM-DD.") from exc


# ---------------------------------------------------------------------------
# Clientes
# ---------------------------------------------------------------------------


def list_clientes(
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    """Lista los clientes registrados ordenados alfabéticamente."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT id, nombre, telefono, creado_en FROM cliente ORDER BY nombre COLLATE NOCASE, id"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_cliente(
    nombre: str,
    telefono: str | None = None,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Registra un nuevo cliente."""
    nombre_limpio = str(nombre or "").strip()
    if not nombre_limpio:
        raise AgendaError("El nombre del cliente es obligatorio.")
    tel_limpio = str(telefono).strip() if telefono and str(telefono).strip() else None

    conn = get_connection(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO cliente (nombre, telefono, creado_en) VALUES (?, ?, ?)",
            (nombre_limpio, tel_limpio, now_bogota_iso()),
        )
        row = conn.execute(
            "SELECT id, nombre, telefono, creado_en FROM cliente WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
        conn.commit()
        return dict(row)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Jornadas y contexto parametrizado (con snapshot inmutable)
# ---------------------------------------------------------------------------


def _cargar_parametros_y_buffers(
    conn: sqlite3.Connection,
    config_id: int | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Carga un registro de parametros_config (activo o snapshot) junto con sus buffers."""
    if config_id is None:
        row = conn.execute(
            "SELECT * FROM parametros_config WHERE activo = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM parametros_config WHERE id = ?",
            (config_id,),
        ).fetchone()

    if row is None:
        raise AgendaError("No existe una configuración de parámetros en la base de datos.")

    buffers_rows = conn.execute(
        """
        SELECT id, parametros_config_id, hora_inicio, hora_fin, etiqueta
        FROM bloque_buffer
        WHERE parametros_config_id = ?
        ORDER BY hora_inicio, hora_fin, id
        """,
        (row["id"],),
    ).fetchall()
    return dict(row), [dict(b) for b in buffers_rows]


def _construir_buffers_engine(
    buffers_bd: list[dict[str, Any]],
    apertura_str: str,
) -> tuple[BloqueBuffer, ...]:
    resultado: list[BloqueBuffer] = []
    for b in buffers_bd:
        ini = minutos_desde_apertura(b["hora_inicio"], apertura_str)
        fin = minutos_desde_apertura(b["hora_fin"], apertura_str)
        resultado.append(BloqueBuffer(inicio=ini, fin=fin, etiqueta=b["etiqueta"]))
    return tuple(resultado)


def _construir_parametros_engine(
    params: dict[str, Any],
    buffers_bd: list[dict[str, Any]],
) -> ParametrosPlaneacion:
    apertura = params.get("apertura")
    cierre = params.get("cierre")
    duracion_T = calcular_duracion_jornada(apertura, cierre)
    if duracion_T is None:
        raise AgendaError("Falta definir la hora de apertura y cierre de la jornada.")
    if params.get("k") is None:
        raise AgendaError("Falta definir el factor de seguridad k.")
    if params.get("grilla_g") is None:
        raise AgendaError("Falta definir la granularidad de grilla g.")

    buffers_eng = _construir_buffers_engine(buffers_bd, apertura)
    try:
        return ParametrosPlaneacion(
            duracion_jornada_T=duracion_T,
            k=float(params["k"]),
            delta=None if params.get("delta") is None else float(params["delta"]),
            grilla_g=int(params["grilla_g"]),
            buffers=buffers_eng,
        )
    except MotorError as exc:
        raise AgendaError(str(exc)) from exc


def get_jornada_por_fecha(
    fecha_iso: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any] | None:
    """Devuelve la jornada real (es_sintetica = 0) asociada a la fecha o None si no existe."""
    fecha_norm = _validar_fecha_iso(fecha_iso)
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM jornada WHERE fecha = ? AND es_sintetica = 0",
            (fecha_norm,),
        ).fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def obtener_contexto_jornada(
    fecha_iso: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Obtiene el contexto completo para planear/visualizar una fecha.

    Si la jornada ya existe en BD, usa su `parametros_snapshot_id` congelado.
    Si aún no existe, usa la configuración activa actual sin crear la jornada todavía.
    """
    fecha_norm = _validar_fecha_iso(fecha_iso)
    conn = get_connection(db_path)
    try:
        jornada_row = conn.execute(
            "SELECT * FROM jornada WHERE fecha = ? AND es_sintetica = 0",
            (fecha_norm,),
        ).fetchone()
        jornada = dict(jornada_row) if jornada_row is not None else None

        snapshot_id = jornada["parametros_snapshot_id"] if jornada else None
        params, buffers_bd = _cargar_parametros_y_buffers(conn, snapshot_id)
        duracion_T = calcular_duracion_jornada(params.get("apertura"), params.get("cierre"))

        cabinas_rows = conn.execute(
            "SELECT id, nombre, colaboradora FROM cabina ORDER BY id"
        ).fetchall()
        cabinas = [dict(c) for c in cabinas_rows]

        return {
            "fecha": fecha_norm,
            "fecha_col": formatear_fecha_col(fecha_norm),
            "jornada": jornada,
            "estado_jornada": jornada["estado"] if jornada else "abierta",
            "parametros": params,
            "buffers": buffers_bd,
            "duracion_T": duracion_T,
            "cabinas": cabinas,
            "usa_snapshot_congelado": snapshot_id is not None,
        }
    finally:
        conn.close()


def _obtener_o_crear_jornada_conn(
    conn: sqlite3.Connection,
    fecha_iso: str,
) -> dict[str, Any]:
    """Obtiene la jornada real de `fecha_iso` o la crea congelando los snapshots activos."""
    row = conn.execute(
        "SELECT * FROM jornada WHERE fecha = ? AND es_sintetica = 0",
        (fecha_iso,),
    ).fetchone()
    if row is not None:
        return dict(row)

    params, _ = _cargar_parametros_y_buffers(conn, None)
    procs_rows = conn.execute(
        """
        SELECT id, nombre, categoria, mu, sigma, rho, requiere_maquina, activo
        FROM procedimiento
        WHERE activo = 1
        ORDER BY id
        """
    ).fetchall()
    procs_snapshot = json.dumps([dict(r) for r in procs_rows], ensure_ascii=False)

    cur = conn.execute(
        """
        INSERT INTO jornada (
            fecha, estado, es_sintetica, etiqueta_sintetica,
            parametros_snapshot_id, procedimientos_snapshot_json, creado_en
        )
        VALUES (?, 'abierta', 0, NULL, ?, ?, ?)
        """,
        (fecha_iso, params["id"], procs_snapshot, now_bogota_iso()),
    )
    nueva = conn.execute(
        "SELECT * FROM jornada WHERE id = ?", (cur.lastrowid,)
    ).fetchone()
    return dict(nueva)


# ---------------------------------------------------------------------------
# Citas de una jornada
# ---------------------------------------------------------------------------


def _listar_citas_conn(
    conn: sqlite3.Connection,
    jornada_id: int,
    apertura_str: str,
    *,
    incluir_canceladas: bool = False,
) -> list[dict[str, Any]]:
    where_estado = "" if incluir_canceladas else "AND ci.estado = 'confirmada'"
    rows = conn.execute(
        f"""
        SELECT
            ci.id,
            ci.jornada_id,
            ci.cliente_id,
            cl.nombre AS cliente_nombre,
            cl.telefono AS cliente_telefono,
            ci.procedimiento_id,
            p.nombre AS procedimiento_nombre,
            p.categoria AS procedimiento_categoria,
            p.mu AS procedimiento_mu,
            p.sigma AS procedimiento_sigma,
            p.rho AS procedimiento_rho,
            p.requiere_maquina,
            ci.s_n,
            ci.c_n,
            cab.nombre AS cabina_nombre,
            cab.colaboradora AS cabina_colaboradora,
            ci.delta_reservado,
            ci.delta_exacto,
            ci.estado,
            ci.origen,
            ci.registro_decision_json,
            ci.creado_en
        FROM cita ci
        JOIN cliente cl ON cl.id = ci.cliente_id
        JOIN procedimiento p ON p.id = ci.procedimiento_id
        JOIN cabina cab ON cab.id = ci.c_n
        WHERE ci.jornada_id = ? {where_estado}
        ORDER BY ci.s_n, ci.c_n, ci.id
        """,
        (jornada_id,),
    ).fetchall()

    resultado: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["requiere_maquina"] = bool(item["requiere_maquina"])
        item["fin_reservado"] = item["s_n"] + item["delta_reservado"]
        if apertura_str:
            item["hora_inicio"] = minutos_a_hhmm(item["s_n"], apertura_str)
            item["hora_fin"] = minutos_a_hhmm(item["fin_reservado"], apertura_str)
            item["rango_horario"] = f"{item['hora_inicio']} – {item['hora_fin']}"
        else:
            item["hora_inicio"] = None
            item["hora_fin"] = None
            item["rango_horario"] = None
        try:
            item["registro_decision"] = json.loads(item["registro_decision_json"])
        except (TypeError, ValueError):
            item["registro_decision"] = {}
        resultado.append(item)
    return resultado


def list_citas_jornada(
    fecha_iso: str,
    *,
    incluir_canceladas: bool = False,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    """Lista las citas de la jornada real correspondiente a `fecha_iso`."""
    fecha_norm = _validar_fecha_iso(fecha_iso)
    conn = get_connection(db_path)
    try:
        jornada = conn.execute(
            "SELECT id, parametros_snapshot_id FROM jornada WHERE fecha = ? AND es_sintetica = 0",
            (fecha_norm,),
        ).fetchone()
        if jornada is None:
            return []
        params, _ = _cargar_parametros_y_buffers(conn, jornada["parametros_snapshot_id"])
        return _listar_citas_conn(
            conn,
            jornada["id"],
            params.get("apertura") or "",
            incluir_canceladas=incluir_canceladas,
        )
    finally:
        conn.close()


def obtener_cita_detalle(
    cita_id: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any] | None:
    """Devuelve el detalle completo de una cita por su ID."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT ci.jornada_id, j.parametros_snapshot_id
            FROM cita ci
            JOIN jornada j ON j.id = ci.jornada_id
            WHERE ci.id = ?
            """,
            (cita_id,),
        ).fetchone()
        if row is None:
            return None
        params, _ = _cargar_parametros_y_buffers(conn, row["parametros_snapshot_id"])
        citas = _listar_citas_conn(
            conn,
            row["jornada_id"],
            params.get("apertura") or "",
            incluir_canceladas=True,
        )
        for c in citas:
            if c["id"] == cita_id:
                return c
        return None
    finally:
        conn.close()


def _citas_a_engine(citas_confirmadas: list[dict[str, Any]]) -> list[CitaPlaneada]:
    return [
        CitaPlaneada(
            id=c["id"],
            procedimiento_id=c["procedimiento_id"],
            s_n=int(c["s_n"]),
            c_n=int(c["c_n"]),
            delta_reservado=int(c["delta_reservado"]),
            requiere_maquina=bool(c["requiere_maquina"]),
            delta_exacto=float(c["delta_exacto"]),
        )
        for c in citas_confirmadas
        if c["estado"] == "confirmada"
    ]


def _cargar_procedimiento_spec(
    conn: sqlite3.Connection,
    procedimiento_id: int,
    *,
    delta_config: float | None,
) -> ProcedimientoSpec:
    row = conn.execute(
        """
        SELECT id, nombre, categoria, mu, sigma, rho, requiere_maquina, activo
        FROM procedimiento
        WHERE id = ?
        """,
        (procedimiento_id,),
    ).fetchone()
    if row is None:
        raise AgendaError("El procedimiento seleccionado no existe.")
    if not row["activo"]:
        raise AgendaError(f"El procedimiento '{row['nombre']}' está inactivo y no se puede agendar.")

    faltantes: list[str] = []
    if row["sigma"] is None:
        faltantes.append("σ (desviación estándar)")
    if row["rho"] is None:
        faltantes.append("ρ (alistamiento y bioseguridad)")
    if bool(row["requiere_maquina"]) and delta_config is None:
        faltantes.append("δ (margen de higienización láser)")

    if faltantes:
        raise AgendaError(
            f"El procedimiento '{row['nombre']}' no puede agendarse porque falta definir: "
            + ", ".join(faltantes)
            + "."
        )

    return ProcedimientoSpec(
        id=int(row["id"]),
        nombre=row["nombre"],
        mu=float(row["mu"]),
        sigma=float(row["sigma"]),
        rho=float(row["rho"]),
        requiere_maquina=bool(row["requiere_maquina"]),
    )


# ---------------------------------------------------------------------------
# Evaluación de disponibilidad (Heurística + Sugerencia de próximos días)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvaluacionSolicitud:
    """Resultado enriquecido de evaluar una solicitud de cita en una fecha."""

    fecha: str
    fecha_col: str
    apertura: str
    cierre: str
    duracion_T: int
    grilla_g: int
    procedimiento: ProcedimientoSpec
    resultado_motor: ResultadoPlaneacion
    sugerencias_proximos_dias: tuple[dict[str, Any], ...]
    ventana_inicio_min: int | None
    ventana_fin_min: int | None


def _resolver_ventana_minutos(
    ventana_inicio_hhmm: str | None,
    ventana_fin_hhmm: str | None,
    apertura_str: str,
    duracion_T: int,
) -> tuple[int | None, int | None]:
    if not ventana_inicio_hhmm and not ventana_fin_hhmm:
        return None, None
    v_ini = (
        minutos_desde_apertura(ventana_inicio_hhmm, apertura_str)
        if ventana_inicio_hhmm
        else 0
    )
    v_fin = (
        minutos_desde_apertura(ventana_fin_hhmm, apertura_str)
        if ventana_fin_hhmm
        else duracion_T
    )
    if v_ini < 0 or v_fin > duracion_T:
        raise AgendaError(
            "La ventana horaria preferida debe estar dentro del horario de atención."
        )
    if v_fin <= v_ini:
        raise AgendaError(
            "La hora de fin de la ventana preferida debe ser posterior a la hora de inicio."
        )
    return v_ini, v_fin


def evaluar_solicitud_cita(
    *,
    fecha_iso: str,
    procedimiento_id: int,
    ventana_inicio_hhmm: str | None = None,
    ventana_fin_hhmm: str | None = None,
    num_alternativas: int = 3,
    dias_busqueda_alternos: int = 14,
    max_sugerencias_dias: int = 5,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> EvaluacionSolicitud:
    """Ejecuta el motor constructivo para una solicitud en `fecha_iso`.

    Si no hay disponibilidad en la fecha elegida, busca automáticamente los
    próximos días con cupo usando `engine.planner.sugerir_proximos_dias`.
    """
    fecha_norm = _validar_fecha_iso(fecha_iso)
    completitud = evaluar_completitud(db_path)
    if not completitud.listo_para_agendar:
        raise AgendaError(
            "El agendamiento está bloqueado porque faltan parámetros del modelo: "
            + "; ".join(completitud.mensajes_bloqueo_agendar)
        )

    conn = get_connection(db_path)
    try:
        jornada = conn.execute(
            "SELECT * FROM jornada WHERE fecha = ? AND es_sintetica = 0",
            (fecha_norm,),
        ).fetchone()
        if jornada is not None and jornada["estado"] == "cerrada":
            raise AgendaError(
                f"La jornada del {formatear_fecha_col(fecha_norm)} está cerrada y no admite nuevas citas."
            )

        snapshot_id = jornada["parametros_snapshot_id"] if jornada else None
        params, buffers_bd = _cargar_parametros_y_buffers(conn, snapshot_id)
        params_eng = _construir_parametros_engine(params, buffers_bd)
        apertura_str = params["apertura"]
        cierre_str = params["cierre"]

        proc_spec = _cargar_procedimiento_spec(
            conn,
            procedimiento_id,
            delta_config=params_eng.delta,
        )

        v_ini, v_fin = _resolver_ventana_minutos(
            ventana_inicio_hhmm,
            ventana_fin_hhmm,
            apertura_str,
            params_eng.duracion_jornada_T,
        )

        citas_hoy_bd = (
            _listar_citas_conn(conn, jornada["id"], apertura_str, incluir_canceladas=False)
            if jornada is not None
            else []
        )
        citas_hoy_eng = _citas_a_engine(citas_hoy_bd)

        resultado = planear_solicitud(
            procedimiento=proc_spec,
            parametros=params_eng,
            citas_confirmadas=citas_hoy_eng,
            ventana_inicio=v_ini,
            ventana_fin=v_fin,
            num_alternativas=num_alternativas,
        )

        sugerencias_formateadas: list[dict[str, Any]] = []
        if not resultado.disponible and dias_busqueda_alternos > 0:
            # Para días futuros sin jornada creada usamos la configuración activa
            params_activos, buffers_activos = _cargar_parametros_y_buffers(conn, None)
            params_activos_eng = _construir_parametros_engine(params_activos, buffers_activos)
            apertura_activa = params_activos["apertura"]

            fecha_base = date.fromisoformat(fecha_norm)
            agendas_futuras: list[tuple[str, list[CitaPlaneada]]] = []
            for offset in range(1, dias_busqueda_alternos + 1):
                f_iso = (fecha_base + timedelta(days=offset)).isoformat()
                j_fut = conn.execute(
                    "SELECT id, estado, parametros_snapshot_id FROM jornada WHERE fecha = ? AND es_sintetica = 0",
                    (f_iso,),
                ).fetchone()
                if j_fut is not None and j_fut["estado"] == "cerrada":
                    continue
                if j_fut is not None:
                    p_fut, _ = _cargar_parametros_y_buffers(conn, j_fut["parametros_snapshot_id"])
                    citas_fut_bd = _listar_citas_conn(
                        conn,
                        j_fut["id"],
                        p_fut.get("apertura") or apertura_activa,
                        incluir_canceladas=False,
                    )
                    agendas_futuras.append((f_iso, _citas_a_engine(citas_fut_bd)))
                else:
                    agendas_futuras.append((f_iso, []))

            sugerencias_raw: list[SugerenciaDia] = sugerir_proximos_dias(
                procedimiento=proc_spec,
                parametros=params_activos_eng,
                agendas_dias_posteriores=agendas_futuras,
                ventana_inicio=v_ini,
                ventana_fin=v_fin,
                max_sugerencias=max_sugerencias_dias,
            )
            for s in sugerencias_raw:
                f_iso = str(s.etiqueta_dia)
                rec = s.recomendada
                sugerencias_formateadas.append(
                    {
                        "fecha": f_iso,
                        "fecha_col": formatear_fecha_col(f_iso),
                        "s_n": rec.s_n,
                        "c_n": rec.c_n,
                        "delta_reservado": rec.delta_reservado,
                        "hora_inicio": minutos_a_hhmm(rec.s_n, apertura_activa),
                        "hora_fin": minutos_a_hhmm(rec.fin_reservado, apertura_activa),
                        "rango_horario": formatear_rango_hhmm(
                            rec.s_n, rec.fin_reservado, apertura_activa
                        ),
                        "sobrante": rec.sobrante,
                        "total_franjas_factibles": s.total_franjas_factibles,
                    }
                )

        return EvaluacionSolicitud(
            fecha=fecha_norm,
            fecha_col=formatear_fecha_col(fecha_norm),
            apertura=apertura_str,
            cierre=cierre_str,
            duracion_T=params_eng.duracion_jornada_T,
            grilla_g=params_eng.grilla_g,
            procedimiento=proc_spec,
            resultado_motor=resultado,
            sugerencias_proximos_dias=tuple(sugerencias_formateadas),
            ventana_inicio_min=v_ini,
            ventana_fin_min=v_fin,
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Validación de override manual y confirmación de citas
# ---------------------------------------------------------------------------


def validar_asignacion_manual(
    *,
    fecha_iso: str,
    procedimiento_id: int,
    hora_inicio_hhmm: str,
    cabina_id: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> tuple[ResultadoFactibilidad, CalculoBloque, int]:
    """Valida si una asignación manual (hora_inicio_hhmm, cabina_id) cumple restricciones 1–5.

    Devuelve `(ResultadoFactibilidad, CalculoBloque, s_n_minutos)`.
    """
    fecha_norm = _validar_fecha_iso(fecha_iso)
    conn = get_connection(db_path)
    try:
        jornada = conn.execute(
            "SELECT * FROM jornada WHERE fecha = ? AND es_sintetica = 0",
            (fecha_norm,),
        ).fetchone()
        if jornada is not None and jornada["estado"] == "cerrada":
            raise AgendaError("No se puede agendar en una jornada cerrada.")

        snapshot_id = jornada["parametros_snapshot_id"] if jornada else None
        params, buffers_bd = _cargar_parametros_y_buffers(conn, snapshot_id)
        params_eng = _construir_parametros_engine(params, buffers_bd)
        apertura_str = params["apertura"]

        proc_spec = _cargar_procedimiento_spec(
            conn,
            procedimiento_id,
            delta_config=params_eng.delta,
        )
        bloque = calcular_bloque(proc_spec, k=params_eng.k, delta=params_eng.delta)
        s_n = minutos_desde_apertura(hora_inicio_hhmm, apertura_str)

        citas_hoy_bd = (
            _listar_citas_conn(conn, jornada["id"], apertura_str, incluir_canceladas=False)
            if jornada is not None
            else []
        )
        citas_eng = _citas_a_engine(citas_hoy_bd)

        fact = validar_cita_factible(
            s_n=s_n,
            c_n=int(cabina_id),
            delta_reservado=bloque.delta_reservado,
            requiere_maquina=proc_spec.requiere_maquina,
            citas_existentes=citas_eng,
            buffers=params_eng.buffers,
            duracion_jornada_T=params_eng.duracion_jornada_T,
        )
        return fact, bloque, s_n
    finally:
        conn.close()


def confirmar_cita(
    *,
    fecha_iso: str,
    cliente_id: int,
    procedimiento_id: int,
    s_n: int,
    c_n: int,
    origen: str,
    registro_decision: dict[str, Any] | None = None,
    justificacion_manual: str | None = None,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Confirma y persiste una cita previa revalidación estricta de restricciones 1–5."""
    fecha_norm = _validar_fecha_iso(fecha_iso)
    if origen not in ("recomendada", "alternativa", "manual"):
        raise AgendaError(f"Origen de cita inválido: '{origen}'.")

    completitud = evaluar_completitud(db_path)
    if not completitud.listo_para_agendar:
        raise AgendaError(
            "El agendamiento está bloqueado porque faltan parámetros del modelo."
        )

    conn = get_connection(db_path)
    try:
        cliente = conn.execute(
            "SELECT id, nombre FROM cliente WHERE id = ?",
            (int(cliente_id),),
        ).fetchone()
        if cliente is None:
            raise AgendaError("El cliente seleccionado no existe.")

        jornada = _obtener_o_crear_jornada_conn(conn, fecha_norm)
        if jornada["estado"] == "cerrada":
            raise AgendaError(
                f"La jornada del {formatear_fecha_col(fecha_norm)} está cerrada y no admite nuevas citas."
            )

        params, buffers_bd = _cargar_parametros_y_buffers(
            conn, jornada["parametros_snapshot_id"]
        )
        params_eng = _construir_parametros_engine(params, buffers_bd)
        apertura_str = params["apertura"]

        proc_spec = _cargar_procedimiento_spec(
            conn,
            procedimiento_id,
            delta_config=params_eng.delta,
        )
        bloque = calcular_bloque(proc_spec, k=params_eng.k, delta=params_eng.delta)

        citas_existentes_bd = _listar_citas_conn(
            conn, jornada["id"], apertura_str, incluir_canceladas=False
        )
        citas_existentes_eng = _citas_a_engine(citas_existentes_bd)

        # Revalidación obligatoria de restricciones 1–5 (también protege contra carreras u override inválido)
        fact = validar_cita_factible(
            s_n=int(s_n),
            c_n=int(c_n),
            delta_reservado=bloque.delta_reservado,
            requiere_maquina=proc_spec.requiere_maquina,
            citas_existentes=citas_existentes_eng,
            buffers=params_eng.buffers,
            duracion_jornada_T=params_eng.duracion_jornada_T,
        )
        if not fact.factible:
            raise AgendaError(
                "La franja seleccionada no cumple las restricciones del modelo:\n- "
                + "\n- ".join(fact.violaciones)
            )

        if registro_decision is None:
            reg_dict: dict[str, Any] = {
                "bloque": bloque.a_dict(),
                "regla_decisoria": (
                    "Asignación manual (override)" if origen == "manual" else origen
                ),
                "explicacion": (
                    "Franja elegida manualmente por recepción tras superar la validación "
                    "de restricciones 1–5."
                    if origen == "manual"
                    else f"Franja confirmada con origen '{origen}'."
                ),
            }
        else:
            reg_dict = dict(registro_decision)
            reg_dict.setdefault("bloque", bloque.a_dict())

        reg_dict["origen"] = origen
        reg_dict["s_n"] = int(s_n)
        reg_dict["c_n"] = int(c_n)
        reg_dict["hora_inicio"] = minutos_a_hhmm(int(s_n), apertura_str)
        reg_dict["hora_fin"] = minutos_a_hhmm(
            int(s_n) + bloque.delta_reservado, apertura_str
        )
        if origen == "manual" and justificacion_manual and justificacion_manual.strip():
            reg_dict["justificacion_manual"] = justificacion_manual.strip()

        cur = conn.execute(
            """
            INSERT INTO cita (
                jornada_id, cliente_id, procedimiento_id,
                s_n, c_n, delta_reservado, delta_exacto,
                estado, origen, registro_decision_json, creado_en
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'confirmada', ?, ?, ?)
            """,
            (
                jornada["id"],
                int(cliente_id),
                int(procedimiento_id),
                int(s_n),
                int(c_n),
                int(bloque.delta_reservado),
                float(bloque.delta_exacto),
                origen,
                json.dumps(reg_dict, ensure_ascii=False),
                now_bogota_iso(),
            ),
        )
        cita_id = int(cur.lastrowid)
        conn.commit()

        citas_actualizadas = _listar_citas_conn(
            conn, jornada["id"], apertura_str, incluir_canceladas=True
        )
        for c in citas_actualizadas:
            if c["id"] == cita_id:
                return c
        raise AgendaError("Error interno al recuperar la cita confirmada.")
    finally:
        conn.close()


def cancelar_cita(
    cita_id: int,
    motivo: str | None = None,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Cancela lógicamente una cita confirmada (no elimina la fila y libera el calendario)."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT ci.id, ci.estado, ci.registro_decision_json,
                   j.id AS jornada_id, j.estado AS jornada_estado,
                   j.parametros_snapshot_id,
                   e.estado_final AS ejecucion_estado
            FROM cita ci
            JOIN jornada j ON j.id = ci.jornada_id
            LEFT JOIN ejecucion e ON e.cita_id = ci.id
            WHERE ci.id = ?
            """,
            (int(cita_id),),
        ).fetchone()
        if row is None:
            raise AgendaError("La cita indicada no existe.")
        if row["jornada_estado"] == "cerrada":
            raise AgendaError("No se puede cancelar una cita de una jornada cerrada.")
        if row["estado"] == "cancelada":
            raise AgendaError("La cita ya se encontraba cancelada.")
        if row["ejecucion_estado"] == "atendida":
            raise AgendaError("No se puede cancelar una cita que ya fue marcada como atendida.")

        try:
            reg = json.loads(row["registro_decision_json"])
        except (TypeError, ValueError):
            reg = {}
        reg["cancelada_en"] = now_bogota_iso()
        if motivo and motivo.strip():
            reg["motivo_cancelacion"] = motivo.strip()

        conn.execute(
            """
            UPDATE cita
            SET estado = 'cancelada', registro_decision_json = ?
            WHERE id = ?
            """,
            (json.dumps(reg, ensure_ascii=False), int(cita_id)),
        )
        conn.commit()

        params, _ = _cargar_parametros_y_buffers(conn, row["parametros_snapshot_id"])
        citas = _listar_citas_conn(
            conn,
            row["jornada_id"],
            params.get("apertura") or "",
            incluir_canceladas=True,
        )
        for c in citas:
            if c["id"] == int(cita_id):
                return c
        raise AgendaError("Error interno al recuperar la cita cancelada.")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Métricas planeadas del día
# ---------------------------------------------------------------------------


def resumen_agenda_dia(
    fecha_iso: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Calcula KPIs de planeación para la fecha seleccionada."""
    ctx = obtener_contexto_jornada(fecha_iso, db_path)
    citas = list_citas_jornada(fecha_iso, incluir_canceladas=False, db_path=db_path)

    duracion_T = ctx["duracion_T"] or 0
    apertura_str = ctx["parametros"].get("apertura")
    minutos_buffer = 0
    if apertura_str and ctx["buffers"]:
        for b in ctx["buffers"]:
            minutos_buffer += minutos_desde_apertura(b["hora_fin"], apertura_str) - minutos_desde_apertura(
                b["hora_inicio"], apertura_str
            )

    tiempo_util_por_cabina = max(0, duracion_T - minutos_buffer)
    capacidad_total_cabinas = tiempo_util_por_cabina * 3

    carga_cabinas = {1: 0, 2: 0, 3: 0}
    minutos_laser = 0
    citas_laser = 0
    for c in citas:
        carga_cabinas[c["c_n"]] = carga_cabinas.get(c["c_n"], 0) + int(c["delta_reservado"])
        if c["requiere_maquina"]:
            citas_laser += 1
            minutos_laser += int(c["delta_reservado"])

    minutos_totales_cabinas = sum(carga_cabinas.values())
    pct_ocupacion_cabinas = (
        (minutos_totales_cabinas / capacidad_total_cabinas) * 100.0
        if capacidad_total_cabinas > 0
        else 0.0
    )
    pct_ocupacion_laser = (
        (minutos_laser / tiempo_util_por_cabina) * 100.0
        if tiempo_util_por_cabina > 0
        else 0.0
    )

    return {
        "total_citas": len(citas),
        "citas_laser": citas_laser,
        "citas_sin_laser": len(citas) - citas_laser,
        "carga_cabinas": carga_cabinas,
        "minutos_totales_cabinas": minutos_totales_cabinas,
        "minutos_laser": minutos_laser,
        "tiempo_util_por_cabina": tiempo_util_por_cabina,
        "pct_ocupacion_cabinas": round(pct_ocupacion_cabinas, 1),
        "pct_ocupacion_laser": round(pct_ocupacion_laser, 1),
    }
