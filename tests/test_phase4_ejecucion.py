"""Pruebas de Fase 4: métricas puras Z₁, Z₂, Z₃, Z, ejecución real y cierre de jornada.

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
    EjecucionError,
    cerrar_jornada,
    guardar_ejecucion_cita,
    obtener_panel_ejecucion,
    precargar_ejecucion_segun_plan,
    previsualizar_cierre_jornada,
)
from engine.metrics import (
    RegistroEjecucionCita,
    calcular_metricas_jornada,
)
from engine.models import BloqueBuffer, MotorError
from ui.components.gantt_ejecucion import construir_gantt_ejecucion


class TestPhase4MetricasYEjecucion(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_phase4.db"
        init_db(self.db_path)

        # Jornada 08:00–12:00 (T = 240 min), buffer 10:00–10:30 (|B| = 30 min -> disponible = 210 min/cabina)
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
            etiqueta="[TEST] Pausa",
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
        self.cliente = create_cliente("Camila Prueba", "3000000000", self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_motor_metricas_calculo_exacto_z1_z2_z3_y_z(self) -> None:
        # T = 240, buffer [120, 150) => |B| = 30 => tiempo disponible por cabina = 210 min
        buffers = (BloqueBuffer(inicio=120, fin=150, etiqueta="Pausa"),)
        registros = [
            # Cabina 1: llega t=0, inicia t=6 (espera=6), termina t=66 (ocupación=60, extra=0, inactivo=150)
            RegistroEjecucionCita(
                cita_id=1,
                procedimiento_nombre="Láser A",
                s_n=0,
                c_n=1,
                delta_reservado=30,
                requiere_maquina=True,
                estado_final="atendida",
                llegada_real=0.0,
                inicio_real=6.0,
                fin_real=66.0,
            ),
            # Cabina 2: llega t=200, inicia t=210 (espera=10), termina t=255
            # En [0, 240] trabaja [210, 240] => U_2 = 30 min; extra = 255 - 240 = 15 min; inactivo = 210 - 30 = 180
            RegistroEjecucionCita(
                cita_id=2,
                procedimiento_nombre="Facial B",
                s_n=200,
                c_n=2,
                delta_reservado=30,
                requiere_maquina=False,
                estado_final="atendida",
                llegada_real=200.0,
                inicio_real=210.0,
                fin_real=255.0,
            ),
            # Cabina 3: no asistió => no entra en Z1, extra=0, U_3=0, inactivo=210
            RegistroEjecucionCita(
                cita_id=3,
                procedimiento_nombre="Facial C",
                s_n=30,
                c_n=3,
                delta_reservado=30,
                requiere_maquina=False,
                estado_final="no_asistio",
            ),
        ]

        res = calcular_metricas_jornada(
            registros,
            duracion_jornada_T=240,
            buffers=buffers,
            tau=10.0,
            w1=0.5,
            w2=0.3,
            w3=0.2,
        )
        # Z1 = (6 + 10) / 2 = 8.0
        self.assertAlmostEqual(res.z1_espera_promedio, 8.0, places=6)
        # Z2 = (0 + 15 + 0) / 3 = 5.0
        self.assertAlmostEqual(res.z2_extra_promedio, 5.0, places=6)
        # Z3 = (150 + 180 + 210) / 3 = 180.0
        self.assertAlmostEqual(res.z3_inactivo_promedio, 180.0, places=6)
        # Z = 0.5*8 + 0.3*5 + 0.2*180 = 4 + 1.5 + 36 = 41.5
        self.assertAlmostEqual(res.z_total, 41.5, places=6)
        self.assertEqual(res.citas_atendidas, 2)
        self.assertEqual(res.citas_no_asistio, 1)

    def test_motor_metricas_validaciones_y_alerta_tolerancia(self) -> None:
        # I_n < a_n debe fallar
        with self.assertRaises(MotorError):
            RegistroEjecucionCita(
                cita_id=10,
                procedimiento_nombre="Test",
                s_n=0,
                c_n=1,
                delta_reservado=30,
                requiere_maquina=False,
                estado_final="atendida",
                llegada_real=15.0,
                inicio_real=10.0,
                fin_real=40.0,
            )

        # Retraso > tau debe generar advertencia
        r_tarde = RegistroEjecucionCita(
            cita_id=11,
            procedimiento_nombre="Láser tardío",
            s_n=0,
            c_n=1,
            delta_reservado=30,
            requiere_maquina=True,
            estado_final="atendida",
            llegada_real=14.0,  # retraso = 14 > tau = 10
            inicio_real=15.0,
            fin_real=45.0,
        )
        res = calcular_metricas_jornada(
            [r_tarde],
            duracion_jornada_T=240,
            buffers=(),
            tau=10.0,
            w1=0.5,
            w2=0.3,
            w3=0.2,
        )
        self.assertTrue(any("retraso de 14.0 min" in adv for adv in res.advertencias))

    def test_flujo_completo_ejecucion_precarga_y_cierre_jornada(self) -> None:
        fecha = "2026-12-21"
        c1 = confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_laser["id"],
            s_n=0,
            c_n=1,
            origen="recomendada",
            db_path=self.db_path,
        )
        c2 = confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_sin_laser["id"],
            s_n=0,
            c_n=2,
            origen="alternativa",
            db_path=self.db_path,
        )

        # Al principio la jornada está abierta y no puede cerrarse por tener pendientes
        p0 = obtener_panel_ejecucion(fecha, self.db_path)
        self.assertEqual(p0["estado_jornada"], "abierta")
        self.assertFalse(p0["resumen"]["puede_cerrar"])
        with self.assertRaises(EjecucionError):
            cerrar_jornada(fecha, self.db_path)

        # Registrar cita 1 con retraso de 12 min (> tau=10) y atendida
        p1 = guardar_ejecucion_cita(
            cita_id=c1["id"],
            estado_final="atendida",
            llegada_hhmm="08:12",
            inicio_hhmm="08:15",
            fin_hhmm="08:45",
            notas="Cliente llegó 12 min tarde",
            db_path=self.db_path,
        )
        self.assertEqual(p1["estado_jornada"], "en_ejecucion")
        self.assertEqual(p1["resumen"]["pendientes_registro"], 1)
        self.assertTrue(p1["citas"][0]["excede_tolerancia"])

        # Precargar la cita 2 pendiente con su horario planeado
        actualizadas = precargar_ejecucion_segun_plan(fecha, solo_pendientes=True, db_path=self.db_path)
        self.assertEqual(actualizadas, 1)

        p2 = obtener_panel_ejecucion(fecha, self.db_path)
        self.assertTrue(p2["resumen"]["puede_cerrar"])

        # Previsualizar cierre y validar Gantt comparativo
        prev = previsualizar_cierre_jornada(fecha, self.db_path)
        self.assertAlmostEqual(prev.z1_espera_promedio, 1.5, places=6)  # (3 + 0) / 2 = 1.5

        fig = construir_gantt_ejecucion(
            citas=p2["citas"],
            buffers=p2["buffers"],
            cabinas=p2["cabinas"],
            apertura_str=p2["parametros"]["apertura"],
            duracion_T=p2["duracion_T"],
            fecha_col=p2["fecha_col"],
        )
        self.assertGreaterEqual(len(fig.data), 8)

        # Cerrar jornada definitivamente
        cierre_res = cerrar_jornada(fecha, self.db_path)
        self.assertEqual(cierre_res["estado"], "cerrada")
        self.assertAlmostEqual(cierre_res["metricas"]["z1_espera_promedio"], 1.5, places=6)

        p3 = obtener_panel_ejecucion(fecha, self.db_path)
        self.assertEqual(p3["estado_jornada"], "cerrada")
        self.assertIsNotNone(p3["evaluacion_guardada"])
        self.assertAlmostEqual(p3["evaluacion_guardada"]["z1"], 1.5, places=6)

        # No debe permitir editar ni volver a cerrar una jornada ya cerrada
        with self.assertRaises(EjecucionError):
            guardar_ejecucion_cita(
                cita_id=c2["id"],
                estado_final="no_asistio",
                db_path=self.db_path,
            )
        with self.assertRaises(EjecucionError):
            cerrar_jornada(fecha, self.db_path)


if __name__ == "__main__":
    unittest.main()
