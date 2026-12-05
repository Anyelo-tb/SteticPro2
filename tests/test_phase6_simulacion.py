"""Pruebas de Fase 6: Simulación Monte Carlo determinista y comparación de estrategias.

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
)
from db.services.simulacion import (
    SimulacionError,
    ejecutar_simulacion_jornada,
    listar_corridas_simulacion,
    listar_jornadas_para_simulacion,
)
from engine.blocks import calcular_bloque
from engine.calendars import validar_cita_factible
from engine.models import BloqueBuffer, ProcedimientoSpec
from engine.simulator import (
    ParametrosSimulacion,
    SolicitudSimulacion,
    generar_agendas_alternativas,
    simular_jornada_monte_carlo,
)
from ui.components.charts_simulacion import (
    construir_grafico_boxplot_estrategias,
    construir_grafico_componentes_estrategias,
    construir_grafico_distribucion_z_real,
)


class TestPhase6Simulacion(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_phase6.db"
        init_db(self.db_path)

        update_parametros(
            apertura="08:00",
            cierre="13:00",
            k=1.0,
            delta=5.0,
            tau=10.0,
            grilla_g=5,
            w1=0.5,
            w2=0.3,
            w3=0.2,
            n_replicas=40,
            seed=12345,
            umbral_muy_favorable=15.0,
            umbral_favorable=40.0,
            umbral_similar=75.0,
            db_path=self.db_path,
        )
        create_buffer(
            hora_inicio="10:30",
            hora_fin="11:00",
            etiqueta="[TEST] Almuerzo",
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
            mu=25.0,
            sigma=4.0,
            rho=5.0,  # Δ = ceil(5 + 25 + 4 + 5) = 39 min
            requiere_maquina=True,
            activo=True,
            db_path=self.db_path,
        )
        update_procedimiento(
            self.proc_sin_laser["id"],
            nombre=self.proc_sin_laser["nombre"],
            categoria=self.proc_sin_laser["categoria"],
            mu=30.0,
            sigma=5.0,
            rho=5.0,  # Δ = ceil(5 + 30 + 5) = 40 min
            requiere_maquina=False,
            activo=True,
            db_path=self.db_path,
        )
        self.cliente = create_cliente("Camila Simulación", "3120000000", self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_motor_puro_determinismo_por_seed_y_factibilidad_agendas(self) -> None:
        p_laser = ProcedimientoSpec(1, "Láser", mu=25.0, sigma=4.0, rho=5.0, requiere_maquina=True)
        p_facial = ProcedimientoSpec(2, "Facial", mu=30.0, sigma=5.0, rho=5.0, requiere_maquina=False)
        d_laser = calcular_bloque(p_laser, k=1.0, delta=5.0).delta_reservado
        d_facial = calcular_bloque(p_facial, k=1.0, delta=5.0).delta_reservado

        buffers = (BloqueBuffer(150, 180, "[TEST] Buffer"),)
        solicitudes = [
            SolicitudSimulacion(1, p_laser, s_n_real=0, c_n_real=1, delta_reservado_real=d_laser, orden_creacion=0),
            SolicitudSimulacion(2, p_facial, s_n_real=0, c_n_real=2, delta_reservado_real=d_facial, orden_creacion=1),
            SolicitudSimulacion(3, p_laser, s_n_real=40, c_n_real=3, delta_reservado_real=d_laser, orden_creacion=2),
            SolicitudSimulacion(4, p_facial, s_n_real=50, c_n_real=1, delta_reservado_real=d_facial, orden_creacion=3),
        ]
        params = ParametrosSimulacion(
            duracion_jornada_T=300,
            k=1.0,
            delta=5.0,
            tau=10.0,
            grilla_g=5,
            w1=0.5,
            w2=0.3,
            w3=0.2,
            n_replicas=35,
            seed=999,
            umbral_muy_favorable=15.0,
            umbral_favorable=40.0,
            umbral_similar=75.0,
            buffers=buffers,
        )

        # Verificar que todas las agendas alternativas cumplen las restricciones 1–5
        agendas = generar_agendas_alternativas(solicitudes, params)
        self.assertGreaterEqual(len(agendas), 4)
        for ag in agendas:
            acumuladas = []
            for c in ag.citas:
                verif = validar_cita_factible(
                    s_n=c.s_n,
                    c_n=c.c_n,
                    delta_reservado=c.delta_reservado,
                    requiere_maquina=c.requiere_maquina,
                    citas_existentes=acumuladas,
                    buffers=buffers,
                    duracion_jornada_T=300,
                )
                self.assertTrue(
                    verif.factible,
                    f"Agenda '{ag.clave}' violó restricciones: {verif.violaciones}",
                )
                acumuladas.append(c)

        # Reproducibilidad exacta con el mismo seed
        r1 = simular_jornada_monte_carlo(solicitudes, params, z_real_observado=42.0)
        r2 = simular_jornada_monte_carlo(solicitudes, params, z_real_observado=42.0)
        self.assertEqual(r1.estrategias[0].z_valores, r2.estrategias[0].z_valores)
        self.assertEqual(r1.percentil_z_real, r2.percentil_z_real)
        self.assertEqual(r1.clasificacion_codigo, r2.clasificacion_codigo)

        # Distinto seed produce trayectorias distintas
        params_otro_seed = ParametrosSimulacion(
            duracion_jornada_T=300,
            k=1.0,
            delta=5.0,
            tau=10.0,
            grilla_g=5,
            w1=0.5,
            w2=0.3,
            w3=0.2,
            n_replicas=35,
            seed=1000,
            umbral_muy_favorable=15.0,
            umbral_favorable=40.0,
            umbral_similar=75.0,
            buffers=buffers,
        )
        r3 = simular_jornada_monte_carlo(solicitudes, params_otro_seed, z_real_observado=42.0)
        self.assertNotEqual(r1.estrategias[0].z_valores, r3.estrategias[0].z_valores)

    def test_flujo_servicio_persistencia_corrida_y_graficos(self) -> None:
        fecha = "2026-12-26"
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
            origen="recomendada",
            db_path=self.db_path,
        )
        c3 = confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_laser["id"],
            s_n=40,
            c_n=3,
            origen="alternativa",
            db_path=self.db_path,
        )

        guardar_ejecucion_cita(
            cita_id=c1["id"],
            estado_final="atendida",
            llegada_hhmm="08:00",
            inicio_hhmm="08:02",
            fin_hhmm="08:37",
            db_path=self.db_path,
        )
        guardar_ejecucion_cita(
            cita_id=c2["id"],
            estado_final="atendida",
            llegada_hhmm="08:00",
            inicio_hhmm="08:00",
            fin_hhmm="08:38",
            db_path=self.db_path,
        )
        guardar_ejecucion_cita(
            cita_id=c3["id"],
            estado_final="atendida",
            llegada_hhmm="08:40",
            inicio_hhmm="08:41",
            fin_hhmm="09:16",
            db_path=self.db_path,
        )
        cerrar_jornada(fecha, self.db_path)

        jornadas_sim = listar_jornadas_para_simulacion(self.db_path)
        self.assertEqual(len(jornadas_sim), 1)
        self.assertIsNotNone(jornadas_sim[0]["z_real_observado"])

        salida = ejecutar_simulacion_jornada(fecha, persistir=True, db_path=self.db_path)
        self.assertIsNotNone(salida["corrida_id"])
        res = salida["resultado"]
        self.assertIsNotNone(res.z_real_observado)
        self.assertIsNotNone(res.percentil_z_real)
        self.assertIn(
            res.clasificacion_codigo,
            ("muy_favorable", "favorable", "similar", "desfavorable"),
        )

        corridas = listar_corridas_simulacion(fecha, self.db_path)
        self.assertEqual(len(corridas), 1)
        self.assertEqual(corridas[0]["seed"], 12345)
        self.assertEqual(corridas[0]["n_replicas"], 40)

        # Verificar construcción de figuras Plotly
        fig_hist = construir_grafico_distribucion_z_real(res)
        fig_box = construir_grafico_boxplot_estrategias(res)
        fig_comp = construir_grafico_componentes_estrategias(res)
        self.assertGreaterEqual(len(fig_hist.data), 1)
        self.assertGreaterEqual(len(fig_box.data), 4)
        self.assertEqual(len(fig_comp.data), 3)

        # Validar error si falta parámetro
        update_parametros(
            apertura="08:00",
            cierre="13:00",
            k=1.0,
            delta=5.0,
            tau=10.0,
            grilla_g=5,
            w1=0.5,
            w2=0.3,
            w3=0.2,
            n_replicas=None,
            seed=12345,
            umbral_muy_favorable=15.0,
            umbral_favorable=40.0,
            umbral_similar=75.0,
            db_path=self.db_path,
        )
        with self.assertRaises(SimulacionError):
            ejecutar_simulacion_jornada(fecha, persistir=False, db_path=self.db_path)


if __name__ == "__main__":
    unittest.main()
