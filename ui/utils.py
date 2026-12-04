"""Utilidades de fecha, hora y formato para Colombia (America/Bogota)."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

BOGOTA_TZ = ZoneInfo("America/Bogota")


def hoy_bogota() -> date:
    """Devuelve la fecha actual en la zona horaria America/Bogota."""
    return datetime.now(BOGOTA_TZ).date()


def formatear_fecha(valor: date) -> str:
    """Formatea una fecha en DD/MM/AAAA."""
    return valor.strftime("%d/%m/%Y")


def minutos_a_hhmm(minutos_desde_apertura: int, apertura_hhmm: str) -> str:
    """Convierte minutos desde la apertura a formato 24 h (HH:mm)."""
    horas_ap, mins_ap = map(int, apertura_hhmm.split(":"))
    total_minutos = horas_ap * 60 + mins_ap + int(minutos_desde_apertura)
    horas = (total_minutos // 60) % 24
    mins = total_minutos % 60
    return f"{horas:02d}:{mins:02d}"
