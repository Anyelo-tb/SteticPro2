"""Gestión de la conexión SQLite e inicialización del esquema."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

TZ_BOGOTA = ZoneInfo("America/Bogota")
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "steticpro.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def now_bogota_iso() -> str:
    """Devuelve la fecha y hora actual en zona America/Bogota en formato ISO 8601."""
    return datetime.now(TZ_BOGOTA).isoformat(timespec="seconds")


def get_connection(db_path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Abre una conexión SQLite con claves foráneas activadas y filas tipo diccionario."""
    path = Path(db_path)
    if str(db_path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: str | Path = DEFAULT_DB_PATH) -> Path | str:
    """Crea las tablas definidas en schema.sql y aplica la carga inicial idempotente."""
    from db.seed import seed_initial_data

    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = get_connection(db_path)
    try:
        conn.executescript(schema_sql)
        seed_initial_data(conn)
        conn.commit()
    finally:
        conn.close()
    return db_path
