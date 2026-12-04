"""Capa de persistencia SQLite de SteticPro."""

from db.database import DEFAULT_DB_PATH, get_connection, init_db
from db.seed import seed_initial_data

__all__ = ["DEFAULT_DB_PATH", "get_connection", "init_db", "seed_initial_data"]
