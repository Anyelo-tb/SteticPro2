"""Servicios del módulo de Configuración (Secciones 5.1 y 8.1–8.5 de SPEC.md).

Reglas clave:
- Ningún parámetro del modelo recibe valores por defecto inventados (nacen en NULL).
- Las horas se ingresan y almacenan en formato 24 h `HH:mm`.
- El versionado protege el snapshot de parámetros de cualquier jornada o evaluación previa.
- El cálculo de vista previa de Δ_i usa redondeo hacia arriba (`ceil`) al minuto entero.
"""

from __future__ import annotations

import math
import re
import sqlite3
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

BOGOTA_TZ = ZoneInfo("America/Bogota")
_RE_HHMM = re.compile(r"^(\d{1,2}):(\d{2})$")


class ValidationError(ValueError):
    """Error de validación de dominio en español para la interfaz y la API."""


def _ahora_bogota_iso() -> str:
    return datetime.now(BOGOTA_TZ).isoformat(timespec="seconds")


def normalizar_hhmm(valor: str | None, nombre_campo: str = "hora") -> str | None:
    """Valida y normaliza una hora 24 h (`HH:mm`). Cadena vacía devuelve `None`."""
    if valor is None:
        return None
    texto = str(valor).strip()
    if not texto:
        return None
    coincidencia = _RE_HHMM.match(texto)
    if not coincidencia:
        raise ValidationError(
            f"El campo '{nombre_campo}' debe tener formato 24 h HH:mm (por ejemplo, 08:00 o 18:30)."
        )
    horas = int(coincidencia.group(1))
    minutos = int(coincidencia.group(2))
    if not (0 <= horas <= 23 and 0 <= minutos <= 59):
        raise ValidationError(
            f"El campo '{nombre_campo}' contiene una hora fuera de rango (00:00 a 23:59)."
        )
    return f"{horas:02d}:{minutos:02d}"


def hhmm_a_minutos_dia(hhmm: str) -> int:
    """Convierte una hora `HH:mm` válida en minutos desde las 00:00."""
    normalizada = normalizar_hhmm(hhmm)
    if normalizada is None:
        raise ValidationError("La hora no puede estar vacía.")
    horas, minutos = map(int, normalizada.split(":"))
    return horas * 60 + minutos


def calcular_duracion_jornada_T(
    apertura: str | None, cierre: str | None
) -> int | None:
    """Devuelve la duración T de la jornada en minutos, o `None` si falta algún dato."""
    if not apertura or not cierre:
        return None
    t_ap = hhmm_a_minutos_dia(apertura)
    t_ci = hhmm_a_minutos_dia(cierre)
    if t_ci <= t_ap:
        return None
    return t_ci - t_ap


def _validar_no_negativo(valor: float | None, nombre_campo: str) -> float | None:
    if valor is None:
        return None
    num = float(valor)
    if math.isnan(num) or math.isinf(num) or num < 0:
        raise ValidationError(f"El parámetro '{nombre_campo}' debe ser un número mayor o igual a 0.")
    return num


def _validar_positivo(valor: float | None, nombre_campo: str) -> float:
    if valor is None:
        raise ValidationError(f"El parámetro '{nombre_campo}' es obligatorio.")
    num = float(valor)
    if math.isnan(num) or math.isinf(num) or num <= 0:
        raise ValidationError(f"El parámetro '{nombre_campo}' debe ser mayor que 0.")
    return num


def _validar_entero_positivo_opcional(
    valor: int | float | None, nombre_campo: str
) -> int | None:
    if valor is None:
        return None
    if isinstance(valor, bool):
        raise ValidationError(f"El parámetro '{nombre_campo}' debe ser un entero positivo.")
    if isinstance(valor, float) and not valor.is_integer():
        raise ValidationError(f"El parámetro '{nombre_campo}' debe ser un número entero en minutos.")
    entero = int(valor)
    if entero <= 0:
        raise ValidationError(f"El parámetro '{nombre_campo}' debe ser un entero mayor que 0.")
    return entero


def _obtener_parametros_vigentes_row(conn: sqlite3.Connection) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM parametros_config ORDER BY version DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise RuntimeError(
            "No existe ningún registro en 'parametros_config'. Ejecuta init_db() primero."
        )
    return row


def _parametros_en_uso(conn: sqlite3.Connection, parametros_id: int) -> bool:
    en_jornadas = conn.execute(
        "SELECT COUNT(*) FROM jornadas WHERE parametros_snapshot_id = ?",
        (parametros_id,),
    ).fetchone()[0]
    if en_jornadas > 0:
        return True
    en_eval = conn.execute(
        "SELECT COUNT(*) FROM evaluaciones_jornada WHERE parametros_snapshot_id = ?",
        (parametros_id,),
    ).fetchone()[0]
    return en_eval > 0


def _asegurar_version_editable(
    conn: sqlite3.Connection,
) -> tuple[int, dict[int, int]]:
    """Devuelve un `parametros_id` seguro para editar.

    Si la versión vigente ya está referenciada por una jornada o evaluación,
    crea una nueva versión (`version + 1`) clonando todos los campos y sus
    bloques buffer, y devuelve también el mapeo `{buffer_id_anterior: buffer_id_nuevo}`.
    """
    actual = _obtener_parametros_vigentes_row(conn)
    actual_id = int(actual["id"])
    if not _parametros_en_uso(conn, actual_id):
        return actual_id, {}

    nueva_version = int(actual["version"]) + 1
    ahora = _ahora_bogota_iso()
    cur = conn.execute(
        """
        INSERT INTO parametros_config (
            version, creado_en,
            apertura, cierre, k, delta, tau, grilla_g, w1, w2, w3,
            sim_n_replicas, sim_seed,
            sim_distribucion_duracion, sim_distribucion_desfase,
            umbral_muy_favorable, umbral_favorable, umbral_similar
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            nueva_version,
            ahora,
            actual["apertura"],
            actual["cierre"],
            actual["k"],
            actual["delta"],
            actual["tau"],
            actual["grilla_g"],
            actual["w1"],
            actual["w2"],
            actual["w3"],
            actual["sim_n_replicas"],
            actual["sim_seed"],
            actual["sim_distribucion_duracion"],
            actual["sim_distribucion_desfase"],
            actual["umbral_muy_favorable"],
            actual["umbral_favorable"],
            actual["umbral_similar"],
        ),
    )
    nuevo_id = int(cur.lastrowid)

    buffers_viejos = conn.execute(
        """
        SELECT id, hora_inicio, hora_fin, etiqueta
        FROM bloques_buffer
        WHERE parametros_id = ?
        ORDER BY id
        """,
        (actual_id,),
    ).fetchall()
    mapa_buffers: dict[int, int] = {}
    for buf in buffers_viejos:
        b_cur = conn.execute(
            """
            INSERT INTO bloques_buffer (parametros_id, hora_inicio, hora_fin, etiqueta)
            VALUES (?, ?, ?, ?)
            """,
            (nuevo_id, buf["hora_inicio"], buf["hora_fin"], buf["etiqueta"]),
        )
        mapa_buffers[int(buf["id"])] = int(b_cur.lastrowid)

    return nuevo_id, mapa_buffers


def hay_jornadas_abiertas_con_citas(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Lista jornadas abiertas o en ejecución que ya tienen citas confirmadas."""
    rows = conn.execute(
        """
        SELECT j.id, j.fecha, j.estado, COUNT(c.id) AS citas_confirmadas
        FROM jornadas j
        INNER JOIN citas c ON c.jornada_id = j.id AND c.estado = 'confirmada'
        WHERE j.estado IN ('abierta', 'en_ejecucion')
        GROUP BY j.id, j.fecha, j.estado
        ORDER BY j.fecha
        """
    ).fetchall()
    return [dict(r) for r in rows]


def listar_buffers(
    conn: sqlite3.Connection, parametros_id: int | None = None
) -> list[dict[str, Any]]:
    """Lista los bloques buffer B de la versión indicada (o de la vigente)."""
    if parametros_id is None:
        parametros_id = int(_obtener_parametros_vigentes_row(conn)["id"])
    rows = conn.execute(
        """
        SELECT id, parametros_id, hora_inicio, hora_fin, etiqueta
        FROM bloques_buffer
        WHERE parametros_id = ?
        ORDER BY hora_inicio, hora_fin, id
        """,
        (parametros_id,),
    ).fetchall()
    resultado = []
    for r in rows:
        item = dict(r)
        item["duracion_min"] = hhmm_a_minutos_dia(item["hora_fin"]) - hhmm_a_minutos_dia(
            item["hora_inicio"]
        )
        resultado.append(item)
    return resultado


def obtener_parametros_actuales(conn: sqlite3.Connection) -> dict[str, Any]:
    """Devuelve el diccionario de la versión vigente de parámetros y sus buffers."""
    row = _obtener_parametros_vigentes_row(conn)
    data = dict(row)
    data["duracion_jornada_T"] = calcular_duracion_jornada_T(
        data["apertura"], data["cierre"]
    )
    data["buffers"] = listar_buffers(conn, int(data["id"]))
    return data


def _validar_buffers_dentro_de_jornada(
    buffers: list[dict[str, Any]],
    apertura: str | None,
    cierre: str | None,
) -> None:
    t_ap = hhmm_a_minutos_dia(apertura) if apertura else None
    t_ci = hhmm_a_minutos_dia(cierre) if cierre else None
    for buf in buffers:
        b_ini = hhmm_a_minutos_dia(buf["hora_inicio"])
        b_fin = hhmm_a_minutos_dia(buf["hora_fin"])
        if t_ap is not None and b_ini < t_ap:
            raise ValidationError(
                f"El bloque buffer '{buf['etiqueta']}' ({buf['hora_inicio']}–{buf['hora_fin']}) "
                f"inicia antes de la hora de apertura ({apertura}). Ajusta o elimina el buffer primero."
            )
        if t_ci is not None and b_fin > t_ci:
            raise ValidationError(
                f"El bloque buffer '{buf['etiqueta']}' ({buf['hora_inicio']}–{buf['hora_fin']}) "
                f"termina después de la hora de cierre ({cierre}). Ajusta o elimina el buffer primero."
            )


def actualizar_parametros_globales(
    conn: sqlite3.Connection,
    *,
    apertura: str | None,
    cierre: str | None,
    k: float | None,
    delta: float | None,
    tau: float | None,
    grilla_g: int | float | None,
    w1: float | None,
    w2: float | None,
    w3: float | None,
) -> dict[str, Any]:
    """Valida y guarda los parámetros globales (Sección 8.1), versionando si es necesario."""
    ap_norm = normalizar_hhmm(apertura, "apertura")
    ci_norm = normalizar_hhmm(cierre, "cierre")

    if ap_norm and ci_norm:
        if hhmm_a_minutos_dia(ci_norm) <= hhmm_a_minutos_dia(ap_norm):
            raise ValidationError(
                "La hora de cierre debe ser estrictamente posterior a la hora de apertura."
            )

    k_val = _validar_no_negativo(k, "k (factor de seguridad)")
    delta_val = _validar_no_negativo(delta, "δ (higienización láser)")
    tau_val = _validar_no_negativo(tau, "τ (tolerancia de retraso)")
    g_val = _validar_entero_positivo_opcional(grilla_g, "g (grilla de tiempo)")
    w1_val = _validar_no_negativo(w1, "w1 (peso espera cliente)")
    w2_val = _validar_no_negativo(w2, "w2 (peso tiempo extra)")
    w3_val = _validar_no_negativo(w3, "w3 (peso tiempo inactivo)")

    duracion_T = calcular_duracion_jornada_T(ap_norm, ci_norm)
    if duracion_T is not None and g_val is not None and g_val > duracion_T:
        raise ValidationError(
            f"La grilla g ({g_val} min) no puede ser mayor que la duración total de la jornada T ({duracion_T} min)."
        )

    actual = obtener_parametros_actuales(conn)
    _validar_buffers_dentro_de_jornada(actual["buffers"], ap_norm, ci_norm)

    parametros_id, _ = _asegurar_version_editable(conn)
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
            w3 = ?
        WHERE id = ?
        """,
        (
            ap_norm,
            ci_norm,
            k_val,
            delta_val,
            tau_val,
            g_val,
            w1_val,
            w2_val,
            w3_val,
            parametros_id,
        ),
    )
    conn.commit()
    return obtener_parametros_actuales(conn)


def _validar_buffer_individual(
    conn: sqlite3.Connection,
    *,
    parametros_id: int,
    hora_inicio: str,
    hora_fin: str,
    etiqueta: str,
    excluir_buffer_id: int | None = None,
) -> tuple[str, str, str]:
    ini = normalizar_hhmm(hora_inicio, "hora de inicio del buffer")
    fin = normalizar_hhmm(hora_fin, "hora de fin del buffer")
    if ini is None or fin is None:
        raise ValidationError("La hora de inicio y la hora de fin del bloque buffer son obligatorias.")
    etiqueta_limpia = (etiqueta or "").strip()
    if not etiqueta_limpia:
        raise ValidationError("La etiqueta del bloque buffer es obligatoria (por ejemplo, 'Almuerzo').")

    t_ini = hhmm_a_minutos_dia(ini)
    t_fin = hhmm_a_minutos_dia(fin)
    if t_fin <= t_ini:
        raise ValidationError("La hora de fin del bloque buffer debe ser posterior a la hora de inicio.")

    params = conn.execute(
        "SELECT apertura, cierre FROM parametros_config WHERE id = ?",
        (parametros_id,),
    ).fetchone()
    if params["apertura"] and t_ini < hhmm_a_minutos_dia(params["apertura"]):
        raise ValidationError(
            f"El bloque buffer no puede iniciar antes de la hora de apertura ({params['apertura']})."
        )
    if params["cierre"] and t_fin > hhmm_a_minutos_dia(params["cierre"]):
        raise ValidationError(
            f"El bloque buffer no puede terminar después de la hora de cierre ({params['cierre']})."
        )

    existentes = listar_buffers(conn, parametros_id)
    for otro in existentes:
        if excluir_buffer_id is not None and int(otro["id"]) == excluir_buffer_id:
            continue
        o_ini = hhmm_a_minutos_dia(otro["hora_inicio"])
        o_fin = hhmm_a_minutos_dia(otro["hora_fin"])
        if t_ini < o_fin and t_fin > o_ini:
            raise ValidationError(
                f"El bloque ({ini}–{fin}) se solapa con el buffer existente "
                f"'{otro['etiqueta']}' ({otro['hora_inicio']}–{otro['hora_fin']})."
            )
    return ini, fin, etiqueta_limpia


def agregar_buffer(
    conn: sqlite3.Connection,
    *,
    hora_inicio: str,
    hora_fin: str,
    etiqueta: str,
) -> dict[str, Any]:
    """Agrega un bloque buffer B a la configuración vigente (versionando si aplica)."""
    actual_id = int(_obtener_parametros_vigentes_row(conn)["id"])
    ini, fin, etiqueta_limpia = _validar_buffer_individual(
        conn,
        parametros_id=actual_id,
        hora_inicio=hora_inicio,
        hora_fin=hora_fin,
        etiqueta=etiqueta,
    )
    parametros_id, _ = _asegurar_version_editable(conn)
    cur = conn.execute(
        """
        INSERT INTO bloques_buffer (parametros_id, hora_inicio, hora_fin, etiqueta)
        VALUES (?, ?, ?, ?)
        """,
        (parametros_id, ini, fin, etiqueta_limpia),
    )
    conn.commit()
    nuevo_id = int(cur.lastrowid)
    return next(b for b in listar_buffers(conn, parametros_id) if b["id"] == nuevo_id)


def actualizar_buffer(
    conn: sqlite3.Connection,
    buffer_id: int,
    *,
    hora_inicio: str,
    hora_fin: str,
    etiqueta: str,
) -> dict[str, Any]:
    """Edita un bloque buffer existente de la versión vigente (sin alterar snapshots pasados)."""
    actual_id = int(_obtener_parametros_vigentes_row(conn)["id"])
    existe = conn.execute(
        "SELECT id FROM bloques_buffer WHERE id = ? AND parametros_id = ?",
        (buffer_id, actual_id),
    ).fetchone()
    if existe is None:
        raise ValidationError("El bloque buffer seleccionado no existe en la configuración vigente.")

    ini, fin, etiqueta_limpia = _validar_buffer_individual(
        conn,
        parametros_id=actual_id,
        hora_inicio=hora_inicio,
        hora_fin=hora_fin,
        etiqueta=etiqueta,
        excluir_buffer_id=buffer_id,
    )
    parametros_id, mapa = _asegurar_version_editable(conn)
    target_id = mapa.get(buffer_id, buffer_id)
    conn.execute(
        """
        UPDATE bloques_buffer
        SET hora_inicio = ?, hora_fin = ?, etiqueta = ?
        WHERE id = ? AND parametros_id = ?
        """,
        (ini, fin, etiqueta_limpia, target_id, parametros_id),
    )
    conn.commit()
    return next(b for b in listar_buffers(conn, parametros_id) if b["id"] == target_id)


def eliminar_buffer(conn: sqlite3.Connection, buffer_id: int) -> None:
    """Elimina un bloque buffer de la versión vigente (preservando snapshots pasados)."""
    actual_id = int(_obtener_parametros_vigentes_row(conn)["id"])
    existe = conn.execute(
        "SELECT id FROM bloques_buffer WHERE id = ? AND parametros_id = ?",
        (buffer_id, actual_id),
    ).fetchone()
    if existe is None:
        raise ValidationError("El bloque buffer seleccionado no existe en la configuración vigente.")

    parametros_id, mapa = _asegurar_version_editable(conn)
    target_id = mapa.get(buffer_id, buffer_id)
    conn.execute(
        "DELETE FROM bloques_buffer WHERE id = ? AND parametros_id = ?",
        (target_id, parametros_id),
    )
    conn.commit()


def listar_procedimientos(
    conn: sqlite3.Connection, solo_activos: bool = False
) -> list[dict[str, Any]]:
    """Devuelve la lista de procedimientos registrados."""
    query = """
        SELECT id, nombre, categoria, mu, sigma, rho,
               requiere_maquina, activo, creado_en, actualizado_en
        FROM procedimientos
    """
    if solo_activos:
        query += " WHERE activo = 1"
    query += " ORDER BY activo DESC, categoria, id"
    rows = conn.execute(query).fetchall()
    resultado = []
    for r in rows:
        item = dict(r)
        item["requiere_maquina"] = bool(item["requiere_maquina"])
        item["activo"] = bool(item["activo"])
        resultado.append(item)
    return resultado


def _validar_datos_procedimiento(
    conn: sqlite3.Connection,
    *,
    nombre: str,
    categoria: str,
    mu: float,
    sigma: float | None,
    rho: float | None,
    excluir_id: int | None = None,
) -> tuple[str, str, float, float | None, float | None]:
    nombre_limpio = (nombre or "").strip()
    categoria_limpia = (categoria or "").strip()
    if not nombre_limpio:
        raise ValidationError("El nombre del procedimiento es obligatorio.")
    if not categoria_limpia:
        raise ValidationError("La categoría del procedimiento es obligatoria.")

    duplicado = conn.execute(
        """
        SELECT id FROM procedimientos
        WHERE LOWER(TRIM(nombre)) = LOWER(?)
          AND (? IS NULL OR id != ?)
        """,
        (nombre_limpio, excluir_id, excluir_id),
    ).fetchone()
    if duplicado is not None:
        raise ValidationError(
            f"Ya existe un procedimiento registrado con el nombre '{nombre_limpio}'."
        )

    mu_val = _validar_positivo(mu, "μ (duración media)")
    sigma_val = _validar_no_negativo(sigma, "σ (desviación estándar)")
    rho_val = _validar_no_negativo(rho, "ρ (alistamiento y bioseguridad)")
    return nombre_limpio, categoria_limpia, mu_val, sigma_val, rho_val


def crear_procedimiento(
    conn: sqlite3.Connection,
    *,
    nombre: str,
    categoria: str,
    mu: float,
    sigma: float | None = None,
    rho: float | None = None,
    requiere_maquina: bool = False,
    activo: bool = True,
) -> dict[str, Any]:
    """Crea un nuevo procedimiento en el catálogo."""
    nombre_l, cat_l, mu_v, sigma_v, rho_v = _validar_datos_procedimiento(
        conn,
        nombre=nombre,
        categoria=categoria,
        mu=mu,
        sigma=sigma,
        rho=rho,
    )
    ahora = _ahora_bogota_iso()
    cur = conn.execute(
        """
        INSERT INTO procedimientos (
            nombre, categoria, mu, sigma, rho,
            requiere_maquina, activo, creado_en, actualizado_en
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            nombre_l,
            cat_l,
            mu_v,
            sigma_v,
            rho_v,
            1 if requiere_maquina else 0,
            1 if activo else 0,
            ahora,
            ahora,
        ),
    )
    conn.commit()
    nuevo_id = int(cur.lastrowid)
    return next(p for p in listar_procedimientos(conn) if p["id"] == nuevo_id)


def actualizar_procedimiento(
    conn: sqlite3.Connection,
    proc_id: int,
    *,
    nombre: str,
    categoria: str,
    mu: float,
    sigma: float | None,
    rho: float | None,
    requiere_maquina: bool,
    activo: bool,
) -> dict[str, Any]:
    """Actualiza un procedimiento existente sin eliminar historial."""
    existe = conn.execute(
        "SELECT id FROM procedimientos WHERE id = ?", (proc_id,)
    ).fetchone()
    if existe is None:
        raise ValidationError("El procedimiento seleccionado no existe.")

    nombre_l, cat_l, mu_v, sigma_v, rho_v = _validar_datos_procedimiento(
        conn,
        nombre=nombre,
        categoria=categoria,
        mu=mu,
        sigma=sigma,
        rho=rho,
        excluir_id=proc_id,
    )
    ahora = _ahora_bogota_iso()
    conn.execute(
        """
        UPDATE procedimientos
        SET nombre = ?,
            categoria = ?,
            mu = ?,
            sigma = ?,
            rho = ?,
            requiere_maquina = ?,
            activo = ?,
            actualizado_en = ?
        WHERE id = ?
        """,
        (
            nombre_l,
            cat_l,
            mu_v,
            sigma_v,
            rho_v,
            1 if requiere_maquina else 0,
            1 if activo else 0,
            ahora,
            proc_id,
        ),
    )
    conn.commit()
    return next(p for p in listar_procedimientos(conn) if p["id"] == proc_id)


def cambiar_estado_procedimiento(
    conn: sqlite3.Connection, proc_id: int, activo: bool
) -> dict[str, Any]:
    """Activa o desactiva un procedimiento conservándolo en el historial."""
    existe = conn.execute(
        "SELECT id FROM procedimientos WHERE id = ?", (proc_id,)
    ).fetchone()
    if existe is None:
        raise ValidationError("El procedimiento seleccionado no existe.")
    conn.execute(
        """
        UPDATE procedimientos
        SET activo = ?, actualizado_en = ?
        WHERE id = ?
        """,
        (1 if activo else 0, _ahora_bogota_iso(), proc_id),
    )
    conn.commit()
    return next(p for p in listar_procedimientos(conn) if p["id"] == proc_id)


def calcular_preview_delta(
    proc: dict[str, Any], params: dict[str, Any]
) -> dict[str, Any]:
    """Calcula en vivo Δ_i = ρ_i + μ_i + k·σ_i + m_i·δ (exacto y redondeado con ceil)."""
    faltantes: list[str] = []
    mu = proc.get("mu")
    sigma = proc.get("sigma")
    rho = proc.get("rho")
    usa_maquina = bool(proc.get("requiere_maquina"))
    k = params.get("k")
    delta = params.get("delta")

    if mu is None:
        faltantes.append("μ del procedimiento")
    if rho is None:
        faltantes.append("ρ del procedimiento")
    if sigma is None:
        faltantes.append("σ del procedimiento")
    if k is None:
        faltantes.append("k (factor de seguridad)")
    if usa_maquina and delta is None:
        faltantes.append("δ (higienización láser)")

    if faltantes:
        return {
            "calculable": False,
            "faltantes": faltantes,
            "delta_exacto": None,
            "delta_redondeado": None,
            "desglose": None,
        }

    termino_k_sigma = float(k) * float(sigma)
    termino_m_delta = float(delta) if usa_maquina else 0.0
    delta_exacto = float(rho) + float(mu) + termino_k_sigma + termino_m_delta
    # Pequeña tolerancia numérica para evitar que 20.000000000000004 redondee a 21
    delta_redondeado = int(math.ceil(round(delta_exacto, 9)))

    return {
        "calculable": True,
        "faltantes": [],
        "delta_exacto": round(delta_exacto, 4),
        "delta_redondeado": delta_redondeado,
        "desglose": {
            "rho": float(rho),
            "mu": float(mu),
            "k_por_sigma": round(termino_k_sigma, 4),
            "m_por_delta": round(termino_m_delta, 4),
        },
    }


def listar_cabinas(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Lista las 3 cabinas y sus colaboradoras asignadas."""
    rows = conn.execute(
        "SELECT id, nombre, colaboradora FROM cabinas ORDER BY id"
    ).fetchall()
    return [dict(r) for r in rows]


def actualizar_cabina(
    conn: sqlite3.Connection,
    cabina_id: int,
    *,
    nombre: str,
    colaboradora: str | None,
) -> dict[str, Any]:
    """Actualiza el nombre y la colaboradora de una de las 3 cabinas."""
    if cabina_id not in (1, 2, 3):
        raise ValidationError("Solo existen las cabinas 1, 2 y 3.")
    nombre_limpio = (nombre or "").strip()
    if not nombre_limpio:
        raise ValidationError("El nombre de la cabina es obligatorio.")
    duplicada = conn.execute(
        "SELECT id FROM cabinas WHERE LOWER(TRIM(nombre)) = LOWER(?) AND id != ?",
        (nombre_limpio, cabina_id),
    ).fetchone()
    if duplicada is not None:
        raise ValidationError(f"Ya existe otra cabina con el nombre '{nombre_limpio}'.")

    colab_limpia = (colaboradora or "").strip() or None
    conn.execute(
        "UPDATE cabinas SET nombre = ?, colaboradora = ? WHERE id = ?",
        (nombre_limpio, colab_limpia, cabina_id),
    )
    conn.commit()
    return next(c for c in listar_cabinas(conn) if c["id"] == cabina_id)


def evaluar_completitud(conn: sqlite3.Connection) -> dict[str, Any]:
    """Evalúa el estado de completitud de parámetros requeridos (Sección 8.5).

    - Requeridos para agendar: apertura, cierre (cierre > apertura), k, grilla_g,
      delta (si hay al menos un procedimiento activo con máquina láser), y al menos
      un procedimiento activo con μ, σ y ρ completos.
    - Requeridos para evaluar: los anteriores + τ, w1, w2, w3 (con w1+w2+w3 > 0).
    """
    params = obtener_parametros_actuales(conn)
    activos = listar_procedimientos(conn, solo_activos=True)

    faltantes_agendar: list[dict[str, str]] = []
    hay_laser_activo = any(p["requiere_maquina"] for p in activos)

    if not params["apertura"]:
        faltantes_agendar.append(
            {
                "campo": "apertura",
                "seccion": "Parámetros globales",
                "descripcion": "Hora de apertura del centro (HH:mm).",
            }
        )
    if not params["cierre"]:
        faltantes_agendar.append(
            {
                "campo": "cierre",
                "seccion": "Parámetros globales",
                "descripcion": "Hora de cierre del centro (HH:mm).",
            }
        )
    if params["apertura"] and params["cierre"] and params["duracion_jornada_T"] is None:
        faltantes_agendar.append(
            {
                "campo": "cierre",
                "seccion": "Parámetros globales",
                "descripcion": "La hora de cierre debe ser posterior a la apertura.",
            }
        )
    if params["k"] is None:
        faltantes_agendar.append(
            {
                "campo": "k",
                "seccion": "Parámetros globales",
                "descripcion": "Factor de seguridad k para el bloque reservado.",
            }
        )
    if params["grilla_g"] is None:
        faltantes_agendar.append(
            {
                "campo": "grilla_g",
                "seccion": "Parámetros globales",
                "descripcion": "Tamaño de grilla de tiempo g (minutos).",
            }
        )
    if hay_laser_activo and params["delta"] is None:
        faltantes_agendar.append(
            {
                "campo": "delta",
                "seccion": "Parámetros globales",
                "descripcion": "Margen de higienización δ de la máquina láser (min).",
            }
        )

    procedimientos_listos: list[dict[str, Any]] = []
    procedimientos_incompletos: list[dict[str, Any]] = []
    for proc in activos:
        faltan_proc: list[str] = []
        if proc["sigma"] is None:
            faltan_proc.append("σ")
        if proc["rho"] is None:
            faltan_proc.append("ρ")
        if faltan_proc:
            procedimientos_incompletos.append(
                {
                    "id": proc["id"],
                    "nombre": proc["nombre"],
                    "categoria": proc["categoria"],
                    "faltantes": faltan_proc,
                }
            )
        else:
            procedimientos_listos.append(proc)

    if len(activos) == 0:
        faltantes_agendar.append(
            {
                "campo": "procedimientos",
                "seccion": "Procedimientos",
                "descripcion": "Debe existir al menos un procedimiento activo.",
            }
        )
    elif len(procedimientos_listos) == 0:
        faltantes_agendar.append(
            {
                "campo": "procedimientos",
                "seccion": "Procedimientos",
                "descripcion": "Ningún procedimiento activo tiene definidos σ y ρ.",
            }
        )

    faltantes_evaluar = list(faltantes_agendar)
    if params["tau"] is None:
        faltantes_evaluar.append(
            {
                "campo": "tau",
                "seccion": "Parámetros globales",
                "descripcion": "Tolerancia máxima de retraso τ (minutos).",
            }
        )
    for peso, desc in (
        ("w1", "Peso w1 (espera promedio del cliente Z1)."),
        ("w2", "Peso w2 (tiempo extra promedio Z2)."),
        ("w3", "Peso w3 (tiempo inactivo promedio Z3)."),
    ):
        if params[peso] is None:
            faltantes_evaluar.append(
                {
                    "campo": peso,
                    "seccion": "Parámetros globales",
                    "descripcion": desc,
                }
            )

    if (
        params["w1"] is not None
        and params["w2"] is not None
        and params["w3"] is not None
        and (float(params["w1"]) + float(params["w2"]) + float(params["w3"])) <= 0
    ):
        faltantes_evaluar.append(
            {
                "campo": "w1, w2, w3",
                "seccion": "Parámetros globales",
                "descripcion": "Al menos uno de los pesos w1, w2 o w3 debe ser mayor que 0.",
            }
        )

    return {
        "version": int(params["version"]),
        "puede_agendar": len(faltantes_agendar) == 0,
        "puede_evaluar": len(faltantes_evaluar) == 0,
        "faltantes_agendar": faltantes_agendar,
        "faltantes_evaluar": faltantes_evaluar,
        "procedimientos_listos": procedimientos_listos,
        "procedimientos_incompletos": procedimientos_incompletos,
        "total_activos": len(activos),
    }
