"""Capa de persistencia SQLite para SteticPro."""

from db.database import DEFAULT_DB_PATH, get_connection, init_db
from db.seed import PROCEDIMIENTOS_TABLA_1, seed_initial_data

__all__ = [
    "DEFAULT_DB_PATH",
    "PROCEDIMIENTOS_TABLA_1",
    "get_connection",
    "init_db",
    "seed_initial_data",
]
