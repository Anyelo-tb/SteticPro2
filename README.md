# SteticPro — Punto Láser Center S.A.S. (Sede Manizales)

Aplicación interna en Python + Streamlit para programar citas respetando capacidad de cabinas, tiempos de alistamiento/bioseguridad y el recurso compartido (máquina láser), evaluar la agenda ejecutada mediante la función objetivo $Z$ y compararla mediante simulación.

## Requisitos previos

- Python 3.10 o superior (recomendado Python 3.12).

## Instalación y arranque local (un solo comando tras instalar)

```bash
# 1. Crear y activar entorno virtual (recomendado)
python -m venv .venv
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# Linux / macOS:
source .venv/bin/activate

# 2. Instalar dependencias
pip install -r requirements.txt

# 3. Arrancar la aplicación
streamlit run app.py
```

Al iniciar, la aplicación crea automáticamente la base de datos SQLite en `data/steticpro.db` con:
- Las 3 cabinas sin colaboradora asignada.
- Los 9 procedimientos de la Tabla 1 del informe (`σ` y `ρ` vacíos).
- Un registro inicial de parámetros globales completamente vacío (sin valores inventados).

## Ejecutar pruebas

```bash
pytest -v
```

(También se pueden correr con la biblioteca estándar de Python: `python -m unittest discover -s tests -v`.)

## Despliegue en Streamlit Community Cloud (desde GitHub)

1. Sube esta carpeta a un repositorio en GitHub.
2. En [share.streamlit.io](https://share.streamlit.io), crea una nueva app seleccionando el repositorio, la rama principal y como archivo principal `app.py`.
3. Streamlit instalará automáticamente `requirements.txt` y ejecutará la aplicación.

> **Nota sobre persistencia en Streamlit Cloud:** el disco local de Streamlit Community Cloud se reinicia tras periodos de inactividad o nuevos despliegues. En la Fase 7 se incluirá el botón de respaldo y restauración del archivo SQLite (`steticpro.db`).

## Estructura del proyecto

```text
steticpro/
├─ app.py                  # Punto de entrada Streamlit
├─ engine/                 # Motor matemático puro (sin BD, sin Streamlit, sin I/O)
├─ db/                     # Esquema SQLite, conexión y carga inicial (Tabla 1)
├─ ui/                     # Pantallas y componentes en español
├─ tests/                  # Pruebas automáticas por fase
├─ requirements.txt
└─ README.md
```
