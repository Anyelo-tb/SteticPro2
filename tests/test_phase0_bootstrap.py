"""Pruebas automatizadas de la Fase 0 (bootstrap, esquema y seed)."""

from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

from db.database import get_connection, init_db
from ui.utils import minutos_a_hhmm

PROJECT_ROOT = Path(__file__).resolve().parent.parent

TABLAS_ESPERADAS = {
    "parametros_config",
    "bloques_buffer",
    "procedimientos",
    "cabinas",
    "clientes",
    "jornadas",
    "citas",
    "ejecuciones",
    "evaluaciones_jornada",
    "corridas_simulacion",
}

PROCEDIMIENTOS_ESPERADOS = [
    ("Depilación láser", "Zona Mini", 5.0, 1),
    ("Depilación láser", "Zonas pequeñas", 10.0, 1),
    ("Depilación láser", "Zonas medianas", 20.0, 1),
    ("Depilación láser", "Zonas grandes", 60.0, 1),
    ("Tratamientos faciales", "Limpieza facial, Hydrafacial", 45.0, 0),
    ("Tratamientos faciales", "Plasma, Tensaglow", 60.0, 0),
    ("Masajes", "Relajante localizado y espalda completa", 40.0, 0),
    ("Masajes", "Relajante cuerpo entero", 60.0, 0),
    ("Tratamientos corporales", "Tensalipo, Curvylipo, Celuglow, Tensamax", 60.0, 0),
]

CAMPOS_PARAMETROS_NULL = [
    "apertura",
    "cierre",
    "k",
    "delta",
    "tau",
    "grilla_g",
    "w1",
    "w2",
    "w3",
    "sim_n_replicas",
    "sim_seed",
    "sim_distribucion_duracion",
    "sim_distribucion_desfase",
    "umbral_muy_favorable",
    "umbral_favorable",
    "umbral_similar",
]


class TestPhase0Bootstrap(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_steticpro.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_todas_las_tablas_existen(self) -> None:
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        tablas = {r["name"] for r in rows}
        self.assertTrue(TABLAS_ESPERADAS.issubset(tablas))

    def test_tres_cabinas_sin_colaboradora_inventada(self) -> None:
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT id, nombre, colaboradora FROM cabinas ORDER BY id"
            ).fetchall()
        self.assertEqual(len(rows), 3)
        self.assertEqual([r["id"] for r in rows], [1, 2, 3])
        self.assertEqual(
            [r["nombre"] for r in rows], ["Cabina 1", "Cabina 2", "Cabina 3"]
        )
        for row in rows:
            self.assertIsNone(row["colaboradora"])

    def test_parametros_iniciales_completamente_en_null(self) -> None:
        with get_connection(self.db_path) as conn:
            rows = conn.execute("SELECT * FROM parametros_config").fetchall()
            buffers = conn.execute("SELECT * FROM bloques_buffer").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["version"], 1)
        for campo in CAMPOS_PARAMETROS_NULL:
            self.assertIsNone(
                rows[0][campo],
                f"El parámetro '{campo}' no debe tener valor por defecto inventado",
            )
        self.assertEqual(len(buffers), 0)

    def test_procedimientos_precargados_exactos_sin_sigma_ni_rho(self) -> None:
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT categoria, nombre, mu, sigma, rho, requiere_maquina, activo
                FROM procedimientos
                ORDER BY id
                """
            ).fetchall()
        self.assertEqual(len(rows), 9)
        actuales = [
            (r["categoria"], r["nombre"], float(r["mu"]), r["requiere_maquina"])
            for r in rows
        ]
        self.assertEqual(actuales, PROCEDIMIENTOS_ESPERADOS)
        for row in rows:
            self.assertIsNone(row["sigma"])
            self.assertIsNone(row["rho"])
            self.assertEqual(row["activo"], 1)

    def test_seed_es_idempotente(self) -> None:
        init_db(self.db_path)
        init_db(self.db_path)
        with get_connection(self.db_path) as conn:
            n_procs = conn.execute("SELECT COUNT(*) FROM procedimientos").fetchone()[0]
            n_cabinas = conn.execute("SELECT COUNT(*) FROM cabinas").fetchone()[0]
            n_params = conn.execute("SELECT COUNT(*) FROM parametros_config").fetchone()[0]
        self.assertEqual(n_procs, 9)
        self.assertEqual(n_cabinas, 3)
        self.assertEqual(n_params, 1)

    def test_ejecuciones_no_tiene_cabina_real(self) -> None:
        with get_connection(self.db_path) as conn:
            cols = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(ejecuciones)").fetchall()
            }
        self.assertNotIn("cabina_real", cols)

    def test_engine_es_puro_sin_dependencias_prohibidas(self) -> None:
        prohibidos = {"streamlit", "sqlite3", "db", "ui"}
        engine_dir = PROJECT_ROOT / "engine"
        for py_file in engine_dir.rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        raiz = alias.name.split(".")[0]
                        self.assertNotIn(raiz, prohibidos)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    raiz = node.module.split(".")[0]
                    self.assertNotIn(raiz, prohibidos)

    def test_sintaxis_valida_en_todos_los_archivos_python(self) -> None:
        for py_file in PROJECT_ROOT.rglob("*.py"):
            source = py_file.read_text(encoding="utf-8")
            ast.parse(source, filename=str(py_file))

    def test_conversion_minutos_a_hhmm(self) -> None:
        self.assertEqual(minutos_a_hhmm(0, "08:00"), "08:00")
        self.assertEqual(minutos_a_hhmm(95, "08:00"), "09:35")
        self.assertEqual(minutos_a_hhmm(600, "08:30"), "18:30")


if __name__ == "__main__":
    unittest.main()
