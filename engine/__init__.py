"""Motor matemático puro de SteticPro.

Reglas de aislamiento:
- Sin acceso a base de datos ni sistema de archivos.
- Sin dependencias de Streamlit ni de red.
- Sin llamadas al reloj del sistema.
- Determinista dado un seed y las mismas entradas.
"""

from engine.blocks import calcular_bloque
from engine.calendars import (
    calcular_huecos_cabina,
    calcular_ocupacion_maquina,
    carga_por_cabina,
    maquina_libre_en,
    validar_agenda_completa,
    validar_cita_factible,
)
from engine.metrics import (
    ESTADOS_FINALES_VALIDOS,
    DetalleCabinaMetricas,
    RegistroEjecucionCita,
    ResultadoMetricasJornada,
    calcular_metricas_jornada,
)
from engine.models import (
    CABINAS_VALIDAS,
    BloqueBuffer,
    CalculoBloque,
    CitaPlaneada,
    FranjaCandidata,
    Intervalo,
    MotorError,
    ParametrosPlaneacion,
    ProcedimientoSpec,
    RegistroDecision,
    ResultadoFactibilidad,
    ResultadoPlaneacion,
    SugerenciaDia,
)
from engine.planner import planear_solicitud, sugerir_proximos_dias

__all__ = [
    "CABINAS_VALIDAS",
    "ESTADOS_FINALES_VALIDOS",
    "BloqueBuffer",
    "CalculoBloque",
    "CitaPlaneada",
    "DetalleCabinaMetricas",
    "FranjaCandidata",
    "Intervalo",
    "MotorError",
    "ParametrosPlaneacion",
    "ProcedimientoSpec",
    "RegistroDecision",
    "RegistroEjecucionCita",
    "ResultadoFactibilidad",
    "ResultadoMetricasJornada",
    "ResultadoPlaneacion",
    "SugerenciaDia",
    "calcular_bloque",
    "calcular_huecos_cabina",
    "calcular_metricas_jornada",
    "calcular_ocupacion_maquina",
    "carga_por_cabina",
    "maquina_libre_en",
    "planear_solicitud",
    "sugerir_proximos_dias",
    "validar_agenda_completa",
    "validar_cita_factible",
]
