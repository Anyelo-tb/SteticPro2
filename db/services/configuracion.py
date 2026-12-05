"""Servicios de configuración del modelo, buffers, procedimientos, cabinas y completitud.

Reglas clave:
- Ningún parámetro del modelo recibe valores por defecto inventados; lo no definido se guarda en NULL.
- Las horas se almacenan y validan en formato 24 h (HH:mm).
- El bloque reservado se calcula como:
      delta_exacto = rho + mu + k * sigma + m * delta
      delta_redondeado = ceil(delta_exacto)
- Versionado de integridad: si la versión activa de parametros_config ya está
  referenciada por una jornada o evaluación, cualquier cambio sobre parámetros o
  buffers crea automáticamente una nueva versión, preservando el snapshot histórico.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
import sqlite3
from pathlib import Path
from typing import Any

from db.database import DEFAULT_DB_PATH, get_connection, now_bogota_iso

_HORA_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class ConfiguracionError(ValueError):
    """Error de validación de dominio en la configuración del modelo."""


# ---------------------------------------------------------------------------
# Utilidades de tiempo HH:mm
# ---------------------------------------------------------------------------

def parse_hora_a_minutos(hora_str: str, nombre_campo: str = "hora") -> int:
    """Valida formato estricto HH:mm (24 h) y devuelve minutos desde las 00:00."""
    if not isinstance(hora_str, str):
        raise ConfiguracionError(f"El campo '{nombre_campo}' debe tener formato HH:mm.")
    texto = hora_str.strip()
    match = _HORA_RE.match(texto)
    if not match:
        raise ConfiguracionError(
            f"El campo '{nombre_campo}' debe tener formato 24 h HH:mm (ejemplo: 08:00)."
        )
    horas = int(match.group(1))
    minutos = int(match.group(2))
    return horas * 60 + minutos


def normalizar_hora_opcional(valor: str | None, nombre_campo: str) -> str | None:
    """Devuelve HH:mm normalizado o None si el texto está vacío."""
    if valor is None:
        return None
    texto = valor.strip()
    if not texto:
        return None
    parse_hora_a_minutos(texto, nombre_campo)
    return texto


def minutos_desde_apertura(hora_str: str, apertura_str: str) -> int:
    """Convierte una hora HH:mm a minutos transcurridos desde la hora de apertura."""
    return parse_hora_a_minutos(hora_str, "hora") - parse_hora_a_minutos(
        apertura_str, "apertura"
    )


def calcular_duracion_jornada(apertura: str | None, cierre: str | None) -> int | None:
    """Devuelve T = cierre - apertura en minutos, o None si falta alguno."""
    if not apertura or not cierre:
        return None
    return parse_hora_a_minutos(cierre, "cierre") - parse_hora_a_minutos(
        apertura, "apertura"
    )


# ---------------------------------------------------------------------------
# Dataclasses de lectura y estado
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CalculoDeltaPreview:
    calculable: bool
    delta_exacto: float | None
    delta_redondeado: int | None
    faltantes: tuple[str, ...]
    desglose: str


@dataclass(frozen=True)
class EstadoCompletitud:
    listo_para_agendar: bool
    listo_para_evaluar: bool
    faltantes_globales_agendar: tuple[str, ...]
    faltantes_globales_evaluar: tuple[str, ...]
    procedimientos_activos_total: int
    procedimientos_completos: tuple[dict[str, Any], ...]
    procedimientos_incompletos: tuple[dict[str, Any], ...]
    mensajes_bloqueo_agendar: tuple[str, ...]
    mensajes_bloqueo_evaluar: tuple[str, ...]


# ---------------------------------------------------------------------------
# Ayudantes internos de versionado e integridad
# ---------------------------------------------------------------------------

def _get_active_config_row(conn: sqlite3.Connection) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM parametros_config WHERE activo = 1 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise ConfiguracionError(
            "No existe una configuración activa en la base de datos. Ejecuta init_db()."
        )
    return row


def _config_esta_referenciada(conn: sqlite3.Connection, config_id: int) -> bool:
    en_jornada = conn.execute(
        "SELECT 1 FROM jornada WHERE parametros_snapshot_id = ? LIMIT 1",
        (config_id,),
    ).fetchone()
    if en_jornada is not None:
        return True
    en_eval = conn.execute(
        "SELECT 1 FROM evaluacion_jornada WHERE parametros_snapshot_id = ? LIMIT 1",
        (config_id,),
    ).fetchone()
    return en_eval is not None


def _asegurar_version_editable(conn: sqlite3.Connection) -> sqlite3.Row:
    """Si la versión activa ya está referenciada por una jornada/evaluación, la clona
    a una nueva versión activa junto con sus bloques buffer para preservar snapshots.
    """
    actual = _get_active_config_row(conn)
    if not _config_esta_referenciada(conn, actual["id"]):
        return actual

    nueva_version = int(actual["version"]) + 1
    conn.execute(
        "UPDATE parametros_config SET activo = 0 WHERE id = ?",
        (actual["id"],),
    )
    cursor = conn.execute(
        """
        INSERT INTO parametros_config (
            version, activo,
            apertura, cierre, k, delta, tau, grilla_g,
            w1, w2, w3,
            n_replicas, seed,
            umbral_muy_favorable, umbral_favorable, umbral_similar,
            creado_en
        ) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            nueva_version,
            actual["apertura"],
            actual["cierre"],
            actual["k"],
            actual["delta"],
            actual["tau"],
            actual["grilla_g"],
            actual["w1"],
            actual["w2"],
            actual["w3"],
            actual["n_replicas"],
            actual["seed"],
            actual["umbral_muy_favorable"],
            actual["umbral_favorable"],
            actual["umbral_similar"],
            now_bogota_iso(),
        ),
    )
    nuevo_id = cursor.lastrowid

    buffers = conn.execute(
        """
        SELECT hora_inicio, hora_fin, etiqueta
        FROM bloque_buffer
        WHERE parametros_config_id = ?
        ORDER BY hora_inicio, hora_fin
        """,
        (actual["id"],),
    ).fetchall()
    for b in buffers:
        conn.execute(
            """
            INSERT INTO bloque_buffer (parametros_config_id, hora_inicio, hora_fin, etiqueta)
            VALUES (?, ?, ?, ?)
            """,
            (nuevo_id, b["hora_inicio"], b["hora_fin"], b["etiqueta"]),
        )

    return conn.execute(
        "SELECT * FROM parametros_config WHERE id = ?", (nuevo_id,)
    ).fetchone()


def hay_jornadas_abiertas_con_citas(
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    """Devuelve jornadas abiertas o en ejecución que ya tienen citas confirmadas."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT j.id, j.fecha, j.estado, COUNT(c.id) AS num_citas
            FROM jornada j
            JOIN cita c ON c.jornada_id = j.id AND c.estado = 'confirmada'
            WHERE j.estado IN ('abierta', 'en_ejecucion')
            GROUP BY j.id, j.fecha, j.estado
            ORDER BY j.fecha
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Parámetros globales (Sección 8.1 y 8.7)
# ---------------------------------------------------------------------------

def get_active_parametros(db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    """Devuelve el registro activo de parametros_config como diccionario."""
    conn = get_connection(db_path)
    try:
        row = _get_active_config_row(conn)
        data = dict(row)
        data["duracion_jornada_T"] = calcular_duracion_jornada(
            data["apertura"], data["cierre"]
        )
        return data
    finally:
        conn.close()


def _validar_no_negativo(valor: float | int | None, nombre: str) -> float | None:
    if valor is None:
        return None
    v = float(valor)
    if math.isnan(v) or math.isinf(v):
        raise ConfiguracionError(f"El parámetro '{nombre}' debe ser un número válido.")
    if v < 0:
        raise ConfiguracionError(f"El parámetro '{nombre}' no puede ser negativo.")
    return v


def _validar_entero_positivo(valor: int | float | None, nombre: str) -> int | None:
    if valor is None:
        return None
    if isinstance(valor, bool):
        raise ConfiguracionError(f"El parámetro '{nombre}' debe ser un entero positivo.")
    if isinstance(valor, float) and not valor.is_integer():
        raise ConfiguracionError(f"El parámetro '{nombre}' debe ser un número entero.")
    v = int(valor)
    if v <= 0:
        raise ConfiguracionError(f"El parámetro '{nombre}' debe ser un entero mayor que 0.")
    return v


def _validar_entero_no_negativo(valor: int | float | None, nombre: str) -> int | None:
    if valor is None:
        return None
    if isinstance(valor, bool):
        raise ConfiguracionError(f"El parámetro '{nombre}' debe ser un entero >= 0.")
    if isinstance(valor, float) and not valor.is_integer():
        raise ConfiguracionError(f"El parámetro '{nombre}' debe ser un número entero.")
    v = int(valor)
    if v < 0:
        raise ConfiguracionError(f"El parámetro '{nombre}' no puede ser negativo.")
    return v


def _validar_percentil(valor: float | int | None, nombre: str) -> float | None:
    if valor is None:
        return None
    v = float(valor)
    if math.isnan(v) or math.isinf(v) or v < 0 or v > 100:
        raise ConfiguracionError(
            f"El parámetro '{nombre}' debe estar entre 0 y 100."
        )
    return v


def update_parametros(
    *,
    apertura: str | None = None,
    cierre: str | None = None,
    k: float | None = None,
    delta: float | None = None,
    tau: float | None = None,
    grilla_g: int | None = None,
    w1: float | None = None,
    w2: float | None = None,
    w3: float | None = None,
    n_replicas: int | None = None,
    seed: int | None = None,
    umbral_muy_favorable: float | None = None,
    umbral_favorable: float | None = None,
    umbral_similar: float | None = None,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Valida y guarda los parámetros globales. No inventa valores faltantes (None -> NULL)."""
    apertura_norm = normalizar_hora_opcional(apertura, "Hora de apertura")
    cierre_norm = normalizar_hora_opcional(cierre, "Hora de cierre")

    duracion_t: int | None = None
    if apertura_norm is not None and cierre_norm is not None:
        min_ap = parse_hora_a_minutos(apertura_norm, "Hora de apertura")
        min_ci = parse_hora_a_minutos(cierre_norm, "Hora de cierre")
        if min_ci <= min_ap:
            raise ConfiguracionError(
                "La hora de cierre debe ser posterior a la hora de apertura."
            )
        duracion_t = min_ci - min_ap

    k_val = _validar_no_negativo(k, "Factor de seguridad (k)")
    delta_val = _validar_no_negativo(delta, "Margen láser (δ)")
    tau_val = _validar_no_negativo(tau, "Tolerancia de retraso (τ)")
    g_val = _validar_entero_positivo(grilla_g, "Grilla de inicio (g)")
    if g_val is not None and duracion_t is not None and g_val > duracion_t:
        raise ConfiguracionError(
            f"La grilla de inicio ({g_val} min) no puede superar la duración de la jornada ({duracion_t} min)."
        )

    w1_val = _validar_no_negativo(w1, "Peso espera cliente (w1)")
    w2_val = _validar_no_negativo(w2, "Peso tiempo extra (w2)")
    w3_val = _validar_no_negativo(w3, "Peso inactividad (w3)")
    if (
        w1_val is not None
        and w2_val is not None
        and w3_val is not None
        and (w1_val + w2_val + w3_val) <= 0
    ):
        raise ConfiguracionError(
            "Al menos uno de los pesos (w1, w2, w3) debe ser mayor que 0."
        )

    n_rep_val = _validar_entero_positivo(n_replicas, "Número de réplicas")
    seed_val = _validar_entero_no_negativo(seed, "Semilla (seed)")
    u_mf = _validar_percentil(umbral_muy_favorable, "Umbral muy favorable")
    u_fav = _validar_percentil(umbral_favorable, "Umbral favorable")
    u_sim = _validar_percentil(umbral_similar, "Umbral similar al azar")
    if u_mf is not None and u_fav is not None and u_mf > u_fav:
        raise ConfiguracionError(
            "El umbral 'muy favorable' debe ser menor o igual que 'favorable'."
        )
    if u_fav is not None and u_sim is not None and u_fav > u_sim:
        raise ConfiguracionError(
            "El umbral 'favorable' debe ser menor o igual que 'similar al azar'."
        )
    if u_mf is not None and u_sim is not None and u_mf > u_sim:
        raise ConfiguracionError(
            "El umbral 'muy favorable' debe ser menor o igual que 'similar al azar'."
        )

    conn = get_connection(db_path)
    try:
        actual = _get_active_config_row(conn)
        buffers_actuales = conn.execute(
            """
            SELECT hora_inicio, hora_fin, etiqueta
            FROM bloque_buffer
            WHERE parametros_config_id = ?
            """,
            (actual["id"],),
        ).fetchall()

        # Verificar que los buffers existentes sigan siendo compatibles con el nuevo horario
        if buffers_actuales:
            if apertura_norm is None or cierre_norm is None:
                raise ConfiguracionError(
                    "No puedes vaciar la hora de apertura o cierre mientras existan bloques buffer definidos. "
                    "Elimina primero los bloques buffer o conserva el horario."
                )
            min_ap = parse_hora_a_minutos(apertura_norm, "Hora de apertura")
            min_ci = parse_hora_a_minutos(cierre_norm, "Hora de cierre")
            for b in buffers_actuales:
                b_ini = parse_hora_a_minutos(b["hora_inicio"], "inicio de buffer")
                b_fin = parse_hora_a_minutos(b["hora_fin"], "fin de buffer")
                if b_ini < min_ap or b_fin > min_ci:
                    raise ConfiguracionError(
                        f"El bloque buffer '{b['etiqueta']}' ({b['hora_inicio']}–{b['hora_fin']}) "
                        f"queda fuera del nuevo horario ({apertura_norm}–{cierre_norm}). "
                        "Ajusta o elimina ese buffer antes de cambiar el horario."
                    )

        editable = _asegurar_version_editable(conn)
        conn.execute(
            """
            UPDATE parametros_config
            SET apertura = ?,
                cierre = ?,
                k = ?,
                delta = ?,
                tau = ?,
                grilla_g = ?,
                w1 = ?,
                w2 = ?,
                w3 = ?,
                n_replicas = ?,
                seed = ?,
                umbral_muy_favorable = ?,
                umbral_favorable = ?,
                umbral_similar = ?
            WHERE id = ?
            """,
            (
                apertura_norm,
                cierre_norm,
                k_val,
                delta_val,
                tau_val,
                g_val,
                w1_val,
                w2_val,
                w3_val,
                n_rep_val,
                seed_val,
                u_mf,
                u_fav,
                u_sim,
                editable["id"],
            ),
        )
        conn.commit()
        updated = conn.execute(
            "SELECT * FROM parametros_config WHERE id = ?", (editable["id"],)
        ).fetchone()
        data = dict(updated)
        data["duracion_jornada_T"] = calcular_duracion_jornada(
            data["apertura"], data["cierre"]
        )
        return data
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Bloques buffer B (Sección 8.2)
# ---------------------------------------------------------------------------

def list_buffers(db_path: str | Path = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    """Lista los bloques buffer de la versión activa de configuración ordenados por hora."""
    conn = get_connection(db_path)
    try:
        config = _get_active_config_row(conn)
        rows = conn.execute(
            """
            SELECT id, parametros_config_id, hora_inicio, hora_fin, etiqueta
            FROM bloque_buffer
            WHERE parametros_config_id = ?
            ORDER BY hora_inicio, hora_fin
            """,
            (config["id"],),
        ).fetchall()
        resultado: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            ini_m = parse_hora_a_minutos(r["hora_inicio"], "hora_inicio")
            fin_m = parse_hora_a_minutos(r["hora_fin"], "hora_fin")
            item["duracion_min"] = fin_m - ini_m
            if config["apertura"]:
                item["inicio_desde_apertura"] = minutos_desde_apertura(
                    r["hora_inicio"], config["apertura"]
                )
                item["fin_desde_apertura"] = minutos_desde_apertura(
                    r["hora_fin"], config["apertura"]
                )
            else:
                item["inicio_desde_apertura"] = None
                item["fin_desde_apertura"] = None
            resultado.append(item)
        return resultado
    finally:
        conn.close()


def _validar_buffer_contra_config(
    conn: sqlite3.Connection,
    config: sqlite3.Row,
    hora_inicio: str,
    hora_fin: str,
    etiqueta: str,
    excluir_buffer_id: int | None = None,
) -> tuple[str, str, str]:
    etiq = (etiqueta or "").strip()
    if not etiq:
        raise ConfiguracionError("La etiqueta del bloque buffer es obligatoria (ej. 'Almuerzo').")

    if not config["apertura"] or not config["cierre"]:
        raise ConfiguracionError(
            "Define primero la hora de apertura y la hora de cierre antes de configurar bloques buffer."
        )

    ini_str = hora_inicio.strip()
    fin_str = hora_fin.strip()
    ini_m = parse_hora_a_minutos(ini_str, "Hora de inicio del buffer")
    fin_m = parse_hora_a_minutos(fin_str, "Hora de fin del buffer")
    if fin_m <= ini_m:
        raise ConfiguracionError(
            "La hora de fin del bloque buffer debe ser posterior a la hora de inicio."
        )

    ap_m = parse_hora_a_minutos(config["apertura"], "Hora de apertura")
    ci_m = parse_hora_a_minutos(config["cierre"], "Hora de cierre")
    if ini_m < ap_m or fin_m > ci_m:
        raise ConfiguracionError(
            f"El bloque buffer ({ini_str}–{fin_str}) debe estar dentro del horario de la jornada "
            f"({config['apertura']}–{config['cierre']})."
        )

    existentes = conn.execute(
        """
        SELECT id, hora_inicio, hora_fin, etiqueta
        FROM bloque_buffer
        WHERE parametros_config_id = ?
        """,
        (config["id"],),
    ).fetchall()
    for b in existentes:
        if excluir_buffer_id is not None and b["id"] == excluir_buffer_id:
            continue
        b_ini = parse_hora_a_minutos(b["hora_inicio"], "inicio")
        b_fin = parse_hora_a_minutos(b["hora_fin"], "fin")
        if ini_m < b_fin and b_ini < fin_m:
            raise ConfiguracionError(
                f"El bloque buffer ({ini_str}–{fin_str}) se solapa con '{b['etiqueta']}' "
                f"({b['hora_inicio']}–{b['hora_fin']})."
            )

    return ini_str, fin_str, etiq


def create_buffer(
    *,
    hora_inicio: str,
    hora_fin: str,
    etiqueta: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Crea un bloque buffer B en la configuración activa (versionando si aplica)."""
    conn = get_connection(db_path)
    try:
        actual = _get_active_config_row(conn)
        ini_str, fin_str, etiq = _validar_buffer_contra_config(
            conn, actual, hora_inicio, hora_fin, etiqueta
        )
        editable = _asegurar_version_editable(conn)
        cursor = conn.execute(
            """
            INSERT INTO bloque_buffer (parametros_config_id, hora_inicio, hora_fin, etiqueta)
            VALUES (?, ?, ?, ?)
            """,
            (editable["id"], ini_str, fin_str, etiq),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM bloque_buffer WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def update_buffer(
    buffer_id: int,
    *,
    hora_inicio: str,
    hora_fin: str,
    etiqueta: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Actualiza un bloque buffer existente de la configuración activa."""
    conn = get_connection(db_path)
    try:
        actual = _get_active_config_row(conn)
        objetivo = conn.execute(
            """
            SELECT * FROM bloque_buffer
            WHERE id = ? AND parametros_config_id = ?
            """,
            (buffer_id, actual["id"]),
        ).fetchone()
        if objetivo is None:
            raise ConfiguracionError("El bloque buffer seleccionado no existe en la configuración activa.")

        ini_str, fin_str, etiq = _validar_buffer_contra_config(
            conn, actual, hora_inicio, hora_fin, etiqueta, excluir_buffer_id=buffer_id
        )

        # Si se clona la configuración a una nueva versión, localizamos el buffer clonado equivalente
        editable = _asegurar_version_editable(conn)
        if editable["id"] != actual["id"]:
            clonado = conn.execute(
                """
                SELECT id FROM bloque_buffer
                WHERE parametros_config_id = ?
                  AND hora_inicio = ?
                  AND hora_fin = ?
                  AND etiqueta = ?
                LIMIT 1
                """,
                (
                    editable["id"],
                    objetivo["hora_inicio"],
                    objetivo["hora_fin"],
                    objetivo["etiqueta"],
                ),
            ).fetchone()
            target_id = clonado["id"]
        else:
            target_id = buffer_id

        conn.execute(
            """
            UPDATE bloque_buffer
            SET hora_inicio = ?, hora_fin = ?, etiqueta = ?
            WHERE id = ?
            """,
            (ini_str, fin_str, etiq, target_id),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM bloque_buffer WHERE id = ?", (target_id,)
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def delete_buffer(
    buffer_id: int,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> None:
    """Elimina un bloque buffer de la configuración activa (versionando si aplica)."""
    conn = get_connection(db_path)
    try:
        actual = _get_active_config_row(conn)
        objetivo = conn.execute(
            """
            SELECT * FROM bloque_buffer
            WHERE id = ? AND parametros_config_id = ?
            """,
            (buffer_id, actual["id"]),
        ).fetchone()
        if objetivo is None:
            raise ConfiguracionError("El bloque buffer seleccionado no existe en la configuración activa.")

        editable = _asegurar_version_editable(conn)
        if editable["id"] != actual["id"]:
            clonado = conn.execute(
                """
                SELECT id FROM bloque_buffer
                WHERE parametros_config_id = ?
                  AND hora_inicio = ?
                  AND hora_fin = ?
                  AND etiqueta = ?
                LIMIT 1
                """,
                (
                    editable["id"],
                    objetivo["hora_inicio"],
                    objetivo["hora_fin"],
                    objetivo["etiqueta"],
                ),
            ).fetchone()
            target_id = clonado["id"]
        else:
            target_id = buffer_id

        conn.execute("DELETE FROM bloque_buffer WHERE id = ?", (target_id,))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Procedimientos y vista previa de Delta (Sección 8.3)
# ---------------------------------------------------------------------------

def calcular_delta_preview(
    *,
    mu: float | None,
    sigma: float | None,
    rho: float | None,
    requiere_maquina: bool | int,
    k: float | None,
    delta: float | None,
) -> CalculoDeltaPreview:
    """Calcula la vista previa de Δ_i = ρ_i + μ_i + k·σ_i + m_i·δ con redondeo ceil."""
    usa_maquina = bool(requiere_maquina)
    faltantes: list[str] = []
    if mu is None:
        faltantes.append("μ")
    if rho is None:
        faltantes.append("ρ")
    if sigma is None:
        faltantes.append("σ")
    if k is None:
        faltantes.append("k")
    if usa_maquina and delta is None:
        faltantes.append("δ")

    if faltantes:
        return CalculoDeltaPreview(
            calculable=False,
            delta_exacto=None,
            delta_redondeado=None,
            faltantes=tuple(faltantes),
            desglose=f"Falta definir: {', '.join(faltantes)}",
        )

    termino_maquina = float(delta) if usa_maquina else 0.0
    delta_exacto = float(rho) + float(mu) + float(k) * float(sigma) + termino_maquina
    # Evitar imprecisiones de punto flotante tipo 35.00000000000001 -> 36
    delta_redondeado = math.ceil(round(delta_exacto, 9))
    if usa_maquina:
        desglose = (
            f"ρ({rho:g}) + μ({mu:g}) + k·σ({k:g}×{sigma:g}={k * sigma:g}) + δ({delta:g}) "
            f"= {delta_exacto:.2f} min → {delta_redondeado} min"
        )
    else:
        desglose = (
            f"ρ({rho:g}) + μ({mu:g}) + k·σ({k:g}×{sigma:g}={k * sigma:g}) "
            f"= {delta_exacto:.2f} min → {delta_redondeado} min"
        )
    return CalculoDeltaPreview(
        calculable=True,
        delta_exacto=delta_exacto,
        delta_redondeado=delta_redondeado,
        faltantes=(),
        desglose=desglose,
    )


def list_procedimientos(
    *,
    solo_activos: bool = False,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    """Lista procedimientos con su cálculo en vivo de Δ según los parámetros activos."""
    conn = get_connection(db_path)
    try:
        config = _get_active_config_row(conn)
        sql = "SELECT * FROM procedimiento"
        if solo_activos:
            sql += " WHERE activo = 1"
        sql += " ORDER BY activo DESC, categoria, nombre"
        rows = conn.execute(sql).fetchall()

        resultado: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["requiere_maquina"] = bool(r["requiere_maquina"])
            item["activo"] = bool(r["activo"])
            preview = calcular_delta_preview(
                mu=r["mu"],
                sigma=r["sigma"],
                rho=r["rho"],
                requiere_maquina=r["requiere_maquina"],
                k=config["k"],
                delta=config["delta"],
            )
            item["delta_calculable"] = preview.calculable
            item["delta_exacto"] = preview.delta_exacto
            item["delta_redondeado"] = preview.delta_redondeado
            item["delta_faltantes"] = list(preview.faltantes)
            item["delta_desglose"] = preview.desglose
            resultado.append(item)
        return resultado
    finally:
        conn.close()


def _validar_campos_procedimiento(
    *,
    nombre: str,
    categoria: str,
    mu: float,
    sigma: float | None,
    rho: float | None,
) -> tuple[str, str, float, float | None, float | None]:
    nom = (nombre or "").strip()
    cat = (categoria or "").strip()
    if not nom:
        raise ConfiguracionError("El nombre del procedimiento es obligatorio.")
    if not cat:
        raise ConfiguracionError("La categoría del procedimiento es obligatoria.")
    if mu is None:
        raise ConfiguracionError("La duración media nominal (μ) es obligatoria.")
    mu_val = float(mu)
    if math.isnan(mu_val) or math.isinf(mu_val) or mu_val <= 0:
        raise ConfiguracionError("La duración media nominal (μ) debe ser mayor que 0.")
    sigma_val = _validar_no_negativo(sigma, "Desviación estándar (σ)")
    rho_val = _validar_no_negativo(rho, "Alistamiento y bioseguridad (ρ)")
    return nom, cat, mu_val, sigma_val, rho_val


def create_procedimiento(
    *,
    nombre: str,
    categoria: str,
    mu: float,
    sigma: float | None = None,
    rho: float | None = None,
    requiere_maquina: bool = False,
    activo: bool = True,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Crea un nuevo procedimiento. sigma y rho pueden quedar en NULL si aún no se definen."""
    nom, cat, mu_val, sigma_val, rho_val = _validar_campos_procedimiento(
        nombre=nombre, categoria=categoria, mu=mu, sigma=sigma, rho=rho
    )
    conn = get_connection(db_path)
    try:
        try:
            cursor = conn.execute(
                """
                INSERT INTO procedimiento (
                    nombre, categoria, mu, sigma, rho, requiere_maquina, activo
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (nom, cat, mu_val, sigma_val, rho_val, int(bool(requiere_maquina)), int(bool(activo))),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ConfiguracionError(
                f"Ya existe un procedimiento con el nombre '{nom}'."
            ) from exc
        row = conn.execute(
            "SELECT * FROM procedimiento WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        data = dict(row)
        data["requiere_maquina"] = bool(data["requiere_maquina"])
        data["activo"] = bool(data["activo"])
        return data
    finally:
        conn.close()


def update_procedimiento(
    procedimiento_id: int,
    *,
    nombre: str,
    categoria: str,
    mu: float,
    sigma: float | None,
    rho: float | None,
    requiere_maquina: bool,
    activo: bool,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Actualiza un procedimiento existente sin borrar historial."""
    nom, cat, mu_val, sigma_val, rho_val = _validar_campos_procedimiento(
        nombre=nombre, categoria=categoria, mu=mu, sigma=sigma, rho=rho
    )
    conn = get_connection(db_path)
    try:
        existe = conn.execute(
            "SELECT id FROM procedimiento WHERE id = ?", (procedimiento_id,)
        ).fetchone()
        if existe is None:
            raise ConfiguracionError("El procedimiento seleccionado no existe.")
        try:
            conn.execute(
                """
                UPDATE procedimiento
                SET nombre = ?,
                    categoria = ?,
                    mu = ?,
                    sigma = ?,
                    rho = ?,
                    requiere_maquina = ?,
                    activo = ?
                WHERE id = ?
                """,
                (
                    nom,
                    cat,
                    mu_val,
                    sigma_val,
                    rho_val,
                    int(bool(requiere_maquina)),
                    int(bool(activo)),
                    procedimiento_id,
                ),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ConfiguracionError(
                f"Ya existe otro procedimiento con el nombre '{nom}'."
            ) from exc
        row = conn.execute(
            "SELECT * FROM procedimiento WHERE id = ?", (procedimiento_id,)
        ).fetchone()
        data = dict(row)
        data["requiere_maquina"] = bool(data["requiere_maquina"])
        data["activo"] = bool(data["activo"])
        return data
    finally:
        conn.close()


def set_procedimiento_activo(
    procedimiento_id: int,
    activo: bool,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Activa o desactiva un procedimiento (conservándolo en historial)."""
    conn = get_connection(db_path)
    try:
        existe = conn.execute(
            "SELECT id FROM procedimiento WHERE id = ?", (procedimiento_id,)
        ).fetchone()
        if existe is None:
            raise ConfiguracionError("El procedimiento seleccionado no existe.")
        conn.execute(
            "UPDATE procedimiento SET activo = ? WHERE id = ?",
            (int(bool(activo)), procedimiento_id),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM procedimiento WHERE id = ?", (procedimiento_id,)
        ).fetchone()
        data = dict(row)
        data["requiere_maquina"] = bool(data["requiere_maquina"])
        data["activo"] = bool(data["activo"])
        return data
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Cabinas y colaboradoras (Sección 8.4)
# ---------------------------------------------------------------------------

def list_cabinas(db_path: str | Path = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    """Lista las 3 cabinas ordenadas por id."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT id, nombre, colaboradora FROM cabina ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def update_cabina(
    cabina_id: int,
    *,
    nombre: str,
    colaboradora: str | None,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Actualiza el nombre y/o la colaboradora asignada a una cabina (1..3)."""
    if cabina_id not in (1, 2, 3):
        raise ConfiguracionError("Solo existen las cabinas 1, 2 y 3.")
    nom = (nombre or "").strip()
    if not nom:
        raise ConfiguracionError("El nombre de la cabina no puede quedar vacío.")
    colab = (colaboradora or "").strip() or None

    conn = get_connection(db_path)
    try:
        conn.execute(
            "UPDATE cabina SET nombre = ?, colaboradora = ? WHERE id = ?",
            (nom, colab, cabina_id),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id, nombre, colaboradora FROM cabina WHERE id = ?", (cabina_id,)
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Estado de completitud (Sección 8.5)
# ---------------------------------------------------------------------------

def evaluar_completitud(
    db_path: str | Path = DEFAULT_DB_PATH,
) -> EstadoCompletitud:
    """Evalúa qué parámetros faltan para habilitar Agendamiento y Evaluación."""
    conn = get_connection(db_path)
    try:
        config = _get_active_config_row(conn)
        procs_activos = conn.execute(
            """
            SELECT id, nombre, categoria, mu, sigma, rho, requiere_maquina
            FROM procedimiento
            WHERE activo = 1
            ORDER BY categoria, nombre
            """
        ).fetchall()
    finally:
        conn.close()

    hay_laser_activo = any(bool(p["requiere_maquina"]) for p in procs_activos)

    faltantes_agendar: list[str] = []
    if config["apertura"] is None:
        faltantes_agendar.append("Hora de apertura")
    if config["cierre"] is None:
        faltantes_agendar.append("Hora de cierre")
    if config["k"] is None:
        faltantes_agendar.append("Factor de seguridad (k)")
    if hay_laser_activo and config["delta"] is None:
        faltantes_agendar.append("Margen de higienización láser (δ)")
    if config["grilla_g"] is None:
        faltantes_agendar.append("Grilla de inicio (g)")

    faltantes_evaluar: list[str] = []
    if config["tau"] is None:
        faltantes_evaluar.append("Tolerancia máxima de retraso (τ)")
    if config["w1"] is None:
        faltantes_evaluar.append("Peso espera cliente (w1)")
    if config["w2"] is None:
        faltantes_evaluar.append("Peso tiempo extra (w2)")
    if config["w3"] is None:
        faltantes_evaluar.append("Peso tiempo inactivo (w3)")

    completos: list[dict[str, Any]] = []
    incompletos: list[dict[str, Any]] = []
    for p in procs_activos:
        faltan_p: list[str] = []
        if p["mu"] is None:
            faltan_p.append("μ")
        if p["sigma"] is None:
            faltan_p.append("σ")
        if p["rho"] is None:
            faltan_p.append("ρ")

        info = {
            "id": p["id"],
            "nombre": p["nombre"],
            "categoria": p["categoria"],
            "faltantes": faltan_p,
        }
        if faltan_p:
            incompletos.append(info)
        else:
            completos.append(info)

    mensajes_agendar: list[str] = []
    if faltantes_agendar:
        mensajes_agendar.append(
            "Faltan parámetros globales para agendar: " + ", ".join(faltantes_agendar) + "."
        )
    if len(procs_activos) == 0:
        mensajes_agendar.append("No hay ningún procedimiento activo configurado.")
    elif len(completos) == 0:
        mensajes_agendar.append(
            "Ningún procedimiento activo tiene definidos σ (desviación estándar) y ρ (alistamiento y bioseguridad)."
        )

    listo_agendar = (len(faltantes_agendar) == 0) and (len(completos) > 0)

    mensajes_evaluar: list[str] = list(mensajes_agendar)
    if faltantes_evaluar:
        mensajes_evaluar.append(
            "Faltan parámetros para evaluar la función objetivo Z: "
            + ", ".join(faltantes_evaluar)
            + "."
        )

    listo_evaluar = listo_agendar and (len(faltantes_evaluar) == 0)

    return EstadoCompletitud(
        listo_para_agendar=listo_agendar,
        listo_para_evaluar=listo_evaluar,
        faltantes_globales_agendar=tuple(faltantes_agendar),
        faltantes_globales_evaluar=tuple(faltantes_evaluar),
        procedimientos_activos_total=len(procs_activos),
        procedimientos_completos=tuple(completos),
        procedimientos_incompletos=tuple(incompletos),
        mensajes_bloqueo_agendar=tuple(mensajes_agendar),
        mensajes_bloqueo_evaluar=tuple(mensajes_evaluar),
    )
