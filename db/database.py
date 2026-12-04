"""Gestión de conexión e inicialización de la base de datos SQLite."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from db.schema import SCHEMA_SQL

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "steticpro.db"


def get_connection(db_path: Path | str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Abre una conexión SQLite con claves foráneas habilitadas y filas tipo dict."""
    db_path = Path(db_path)
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path | str = DEFAULT_DB_PATH) -> Path:
    """Crea todas las tablas del esquema y ejecuta la carga inicial idempotente."""
    from db.seed import seed_initial_data

    db_path = Path(db_path)
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        seed_initial_data(conn)
        conn.commit()
    return db_path
