# SteticPro — Programación y Evaluación de Agenda

Aplicación interna desarrollada para **Punto Láser Center S.A.S. (sede Manizales)** como proyecto de Ingeniería Industrial. Permite agendar citas respetando la capacidad de las 3 cabinas, los bloques buffer, los tiempos de alistamiento/bioseguridad y la exclusividad de la máquina depiladora láser, así como registrar la ejecución real, evaluar la función objetivo $Z$ y comparar la agenda frente a alternativas simuladas.

## Requisitos previos

- Python 3.10 o superior (recomendado 3.12)
- `pip`

## Instalación y arranque local (un solo comando tras instalar dependencias)

```bash
pip install -r requirements.txt
streamlit run app.py
```

Al iniciar, la aplicación crea automáticamente la base de datos SQLite en `data/steticpro.db` con:
- Las 3 cabinas (sin colaboradora precargada).
- Los 9 procedimientos nominales de la Tabla 1 del informe (`sigma` y `rho` nacen vacíos).
- Un registro inicial de configuración con todos los parámetros del modelo en blanco (`NULL`), que deben diligenciarse desde la interfaz antes de agendar citas.

## Ejecutar pruebas

Con `pytest`:

```bash
pytest
```

O usando el módulo estándar de Python (sin dependencias externas):

```bash
python -m unittest discover -s tests -v
```

## Despliegue en Streamlit Community Cloud (desde GitHub)

1. Sube esta carpeta a un repositorio en GitHub.
2. En [share.streamlit.io](https://share.streamlit.io/), crea una nueva app apuntando al repositorio y al archivo principal `app.py`.
3. **Nota sobre persistencia:** el almacenamiento local de Streamlit Community Cloud es efímero tras reinicios o redespliegues. En fases posteriores la app incluirá respaldo y restauración del archivo `steticpro.db` desde la interfaz.

## Estructura del proyecto

```text
steticpro/
├─ app.py                  # Punto de entrada de Streamlit
├─ engine/                 # Motor matemático puro (sin BD ni interfaz)
├─ db/                     # Esquema SQLite, conexión y carga inicial (seed)
├─ ui/                     # Componentes y pantallas en español (Colombia)
├─ tests/                  # Pruebas automatizadas por fase
├─ requirements.txt
└─ README.md
```
