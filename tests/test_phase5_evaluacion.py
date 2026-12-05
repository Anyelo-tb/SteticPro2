"""Pruebas de Fase 5: Evaluación de jornadas cerradas, descomposiciones y comparativos.

IMPORTANTE: Todos los valores numéricos usados aquí son FIXTURES SOLO DE PRUEBA.
"""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from db.database import init_db
from db.services.agenda import confirmar_cita, create_cliente
from db.services.configuracion import (
    create_buffer,
    list_procedimientos,
    update_cabina,
    update_parametros,
    update_procedimiento,
)
from db.services.ejecucion import (
    cerrar_jornada,
    guardar_ejecucion_cita,
    precargar_ejecucion_segun_plan,
)
from db.services.evaluacion import (
    EvaluacionError,
    listar_jornadas_evaluadas,
    obtener_detalle_evaluacion,
    obtener_serie_historica_evaluaciones,
)
from ui.components.charts_evaluacion import (
    construir_grafico_cabinas_evaluacion,
    construir_grafico_composicion_z,
    construir_grafico_desviaciones_citas,
    construir_grafico_evolucion_z,
)


class TestPhase5Evaluacion(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_phase5.db"
        init_db(self.db_path)

        # Jornada 08:00–12:00 (T = 240 min), buffer 10:00–10:30 (|B| = 30 min -> disp = 210 min/cabina)
        update_parametros(
            apertura="08:00",
            cierre="12:00",
            k=1.0,
            delta=5.0,
            tau=10.0,
            grilla_g=5,
            w1=0.5,
            w2=0.3,
            w3=0.2,
            db_path=self.db_path,
        )
        create_buffer(
            hora_inicio="10:00",
            hora_fin="10:30",
            etiqueta="[TEST] Descanso",
            db_path=self.db_path,
        )
        update_cabina(1, nombre="Cabina 1", colaboradora="Ana", db_path=self.db_path)
        update_cabina(2, nombre="Cabina 2", colaboradora="Laura", db_path=self.db_path)
        update_cabina(3, nombre="Cabina 3", colaboradora="Sofía", db_path=self.db_path)

        procs = list_procedimientos(db_path=self.db_path)
        self.proc_laser = next(p for p in procs if p["requiere_maquina"])
        self.proc_sin_laser = next(p for p in procs if not p["requiere_maquina"])

        update_procedimiento(
            self.proc_laser["id"],
            nombre=self.proc_laser["nombre"],
            categoria=self.proc_laser["categoria"],
            mu=20.0,
            sigma=0.0,
            rho=5.0,  # Δ = 30 min
            requiere_maquina=True,
            activo=True,
            db_path=self.db_path,
        )
        update_procedimiento(
            self.proc_sin_laser["id"],
            nombre=self.proc_sin_laser["nombre"],
            categoria=self.proc_sin_laser["categoria"],
            mu=25.0,
            sigma=0.0,
            rho=5.0,  # Δ = 30 min
            requiere_maquina=False,
            activo=True,
            db_path=self.db_path,
        )
        self.cliente = create_cliente("Valeria Evaluación", "3110000000", self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_evaluacion_rechaza_jornada_no_cerrada(self) -> None:
        fecha = "2026-12-22"
        confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_laser["id"],
            s_n=0,
            c_n=1,
            origen="recomendada",
            db_path=self.db_path,
        )
        listado = listar_jornadas_evaluadas(self.db_path)
        self.assertEqual(len(listado["evaluadas"]), 0)
        self.assertEqual(len(listado["pendientes"]), 1)

        with self.assertRaises(EvaluacionError):
            obtener_detalle_evaluacion(fecha, self.db_path)

    def test_reporte_evaluacion_descomposicion_inmutabilidad_snapshot_y_graficos(self) -> None:
        # Día 1: 2026-12-23
        f1 = "2026-12-23"
        c1 = confirmar_cita(
            fecha_iso=f1,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_laser["id"],
            s_n=0,
            c_n=1,
            origen="recomendada",
            db_path=self.db_path,
        )
        c2 = confirmar_cita(
            fecha_iso=f1,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_sin_laser["id"],
            s_n=30,
            c_n=2,
            origen="manual",
            db_path=self.db_path,
        )

        # Cita 1: llega 08:00, inicia 08:06 (espera 6 min), termina 08:36 (duración real 36 vs 30)
        guardar_ejecucion_cita(
            cita_id=c1["id"],
            estado_final="atendida",
            llegada_hhmm="08:00",
            inicio_hhmm="08:06",
            fin_hhmm="08:36",
            db_path=self.db_path,
        )
        # Cita 2: llega 08:42 (+12 min > tau=10), inicia 08:46 (espera 4 min), termina 09:16
        guardar_ejecucion_cita(
            cita_id=c2["id"],
            estado_final="atendida",
            llegada_hhmm="08:42",
            inicio_hhmm="08:46",
            fin_hhmm="09:16",
            db_path=self.db_path,
        )
        cerrar_jornada(f1, self.db_path)

        # Cambiar pesos en configuración activa (crea v2 sin alterar snapshot v1 del día 1)
        update_parametros(
            apertura="08:00",
            cierre="12:00",
            k=1.0,
            delta=5.0,
            tau=10.0,
            grilla_g=5,
            w1=0.7,
            w2=0.2,
            w3=0.1,
            db_path=self.db_path,
        )

        # Día 2: 2026-12-24 (100% puntual según plan, cerrado bajo v2)
        f2 = "2026-12-24"
        confirmar_cita(
            fecha_iso=f2,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_laser["id"],
            s_n=0,
            c_n=1,
            origen="recomendada",
            db_path=self.db_path,
        )
        precargar_ejecucion_segun_plan(f2, solo_pendientes=True, db_path=self.db_path)
        cerrar_jornada(f2, self.db_path)

        listado = listar_jornadas_evaluadas(self.db_path)
        self.assertEqual(len(listado["evaluadas"]), 2)
        self.assertEqual(len(listado["pendientes"]), 0)

        det1 = obtener_detalle_evaluacion(f1, self.db_path)
        # Verificar inmutabilidad del snapshot v1 en f1
        self.assertEqual(det1["snapshot"]["version"], 1)
        self.assertAlmostEqual(det1["evaluacion"]["w1_usado"], 0.5, places=6)
        self.assertAlmostEqual(det1["evaluacion"]["w2_usado"], 0.3, places=6)
        self.assertAlmostEqual(det1["evaluacion"]["w3_usado"], 0.2, places=6)

        # Z1 = (6 + 4) / 2 = 5.0; Z2 = 0.0
        # U1 = 30 (08:06-08:36), U2 = 30 (08:46-09:16), U3 = 0 -> inactivos: 180, 180, 210 -> Z3 = 570 / 3 = 190.0
        # Z = 0.5*5 + 0.3*0 + 0.2*190 = 2.5 + 38.0 = 40.5
        self.assertAlmostEqual(det1["evaluacion"]["z1"], 5.0, places=6)
        self.assertAlmostEqual(det1["evaluacion"]["z2"], 0.0, places=6)
        self.assertAlmostEqual(det1["evaluacion"]["z3"], 190.0, places=6)
        self.assertAlmostEqual(det1["evaluacion"]["z_total"], 40.5, places=6)

        # Descomposición porcentual suma 100%
        desc = det1["descomposicion"]
        self.assertAlmostEqual(desc["pct_z1"] + desc["pct_z2"] + desc["pct_z3"], 100.0, places=5)

        # Comparativo con pesos actuales (v2: 0.7, 0.2, 0.1 -> 0.7*5 + 0.1*190 = 22.5)
        comp = det1["comparativo_pesos_actuales"]
        self.assertIsNotNone(comp)
        self.assertTrue(comp["difieren"])
        self.assertAlmostEqual(comp["z_con_pesos_actuales"], 22.5, places=6)

        # Resumen por origen (1 recomendada, 1 manual)
        por_orig = {r["origen"]: r for r in det1["resumen_origen"]}
        self.assertEqual(por_orig["recomendada"]["total_citas"], 1)
        self.assertAlmostEqual(por_orig["recomendada"]["espera_promedio_min"], 6.0, places=6)
        self.assertEqual(por_orig["manual"]["total_citas"], 1)
        self.assertAlmostEqual(por_orig["manual"]["espera_promedio_min"], 4.0, places=6)

        # Serie histórica multi-jornada
        hist = obtener_serie_historica_evaluaciones(self.db_path)
        self.assertEqual(hist["promedios"]["total_jornadas"], 2)
        self.assertEqual(len(hist["serie"]), 2)

        # Construcción de las 4 figuras Plotly de Evaluación
        fig1 = construir_grafico_composicion_z(det1, hist["promedios"])
        fig2 = construir_grafico_cabinas_evaluacion(det1["detalle_cabinas"])
        fig3 = construir_grafico_desviaciones_citas(det1["citas"], tau=10.0)
        fig4 = construir_grafico_evolucion_z(hist["serie"])
        self.assertGreaterEqual(len(fig1.data), 3)
        self.assertGreaterEqual(len(fig2.data), 3)
        self.assertGreaterEqual(len(fig3.data), 2)
        self.assertGreaterEqual(len(fig4.data), 4)


if __name__ == "__main__":
    unittest.main()
