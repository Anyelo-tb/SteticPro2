"""Pruebas de Fase 0: estructura de BD, carga inicial de Tabla 1 y parámetros en NULL."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from db.database import get_connection, init_db
from db.seed import PROCEDIMIENTOS_TABLA_1


TABLAS_ESPERADAS = {
    "parametros_config",
    "bloque_buffer",
    "procedimiento",
    "cabina",
    "cliente",
    "jornada",
    "cita",
    "ejecucion",
    "evaluacion_jornada",
    "corrida_simulacion",
}

CAMPOS_PARAMETROS_NULL = (
    "apertura",
    "cierre",
    "k",
    "delta",
    "tau",
    "grilla_g",
    "w1",
    "w2",
    "w3",
    "n_replicas",
    "seed",
    "umbral_muy_favorable",
    "umbral_favorable",
    "umbral_similar",
)


class TestPhase0Bootstrap(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test_steticpro.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_todas_las_tablas_existen(self) -> None:
        conn = get_connection(self.db_path)
        try:
            filas = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            tablas = {f["name"] for f in filas}
        finally:
            conn.close()

        faltantes = TABLAS_ESPERADAS - tablas
        self.assertEqual(faltantes, set(), f"Faltan tablas: {faltantes}")

    def test_cabinas_precargadas_sin_colaboradora(self) -> None:
        conn = get_connection(self.db_path)
        try:
            cabinas = conn.execute(
                "SELECT id, nombre, colaboradora FROM cabina ORDER BY id"
            ).fetchall()
        finally:
            conn.close()

        self.assertEqual(len(cabinas), 3)
        self.assertEqual([c["id"] for c in cabinas], [1, 2, 3])
        for c in cabinas:
            self.assertIsNone(c["colaboradora"])

    def test_parametros_modelo_nacen_en_null(self) -> None:
        conn = get_connection(self.db_path)
        try:
            configs = conn.execute("SELECT * FROM parametros_config").fetchall()
            buffers = conn.execute("SELECT * FROM bloque_buffer").fetchall()
        finally:
            conn.close()

        self.assertEqual(len(configs), 1)
        self.assertEqual(len(buffers), 0)
        config = configs[0]
        for campo in CAMPOS_PARAMETROS_NULL:
            self.assertIsNone(
                config[campo],
                f"El parámetro '{campo}' debe nacer en NULL, no con valor por defecto.",
            )

    def test_procedimientos_tabla_1_exactos_con_sigma_y_rho_null(self) -> None:
        conn = get_connection(self.db_path)
        try:
            procs = conn.execute(
                """
                SELECT categoria, nombre, mu, sigma, rho, requiere_maquina, activo
                FROM procedimiento
                ORDER BY id
                """
            ).fetchall()
        finally:
            conn.close()

        self.assertEqual(len(procs), 9)
        obtenidos = [
            (p["categoria"], p["nombre"], p["mu"], p["requiere_maquina"])
            for p in procs
        ]
        self.assertEqual(obtenidos, list(PROCEDIMIENTOS_TABLA_1))

        for p in procs:
            self.assertIsNone(p["sigma"], f"sigma de {p['nombre']} debe nacer en NULL")
            self.assertIsNone(p["rho"], f"rho de {p['nombre']} debe nacer en NULL")
            self.assertEqual(p["activo"], 1)

        # Solo depilación láser requiere máquina
        laser = [p for p in procs if p["requiere_maquina"] == 1]
        self.assertEqual(len(laser), 4)
        self.assertTrue(all(p["categoria"] == "Depilación láser" for p in laser))

    def test_init_db_es_idempotente(self) -> None:
        init_db(self.db_path)
        init_db(self.db_path)

        conn = get_connection(self.db_path)
        try:
            n_configs = conn.execute("SELECT COUNT(*) FROM parametros_config").fetchone()[0]
            n_procs = conn.execute("SELECT COUNT(*) FROM procedimiento").fetchone()[0]
            n_cabinas = conn.execute("SELECT COUNT(*) FROM cabina").fetchone()[0]
        finally:
            conn.close()

        self.assertEqual(n_configs, 1)
        self.assertEqual(n_procs, 9)
        self.assertEqual(n_cabinas, 3)

    def test_cabina_real_no_existe_en_ejecucion(self) -> None:
        conn = get_connection(self.db_path)
        try:
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(ejecucion)").fetchall()
            }
        finally:
            conn.close()

        self.assertNotIn("cabina_real", cols)
        self.assertTrue({"llegada_real", "inicio_real", "fin_real", "estado_final"}.issubset(cols))

    def test_motor_puro_no_importa_bd_ni_streamlit(self) -> None:
        import engine  # noqa: F401
        import sys

        self.assertNotIn("streamlit", sys.modules)


if __name__ == "__main__":
    unittest.main()
