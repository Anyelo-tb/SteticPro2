"""Motor matemático puro de SteticPro.

Reglas de diseño de este paquete:
- Sin acceso a base de datos ni a disco.
- Sin dependencias de interfaz (Streamlit) ni de red.
- Sin llamadas a la hora actual del sistema (todo el tiempo entra en minutos desde t=0).
- Determinista dado un `seed`.

Los módulos (`models`, `blocks`, `calendars`, `planner`, `executor`, `objective`,
`simulation`) se implementarán progresivamente a partir de la Fase 2.
"""

__all__: list[str] = []
