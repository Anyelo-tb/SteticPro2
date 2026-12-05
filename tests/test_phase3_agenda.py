"""Pruebas de Fase 3: servicio de Agenda, override manual, snapshots, cancelación y Gantt.

IMPORTANTE: Todos los valores numéricos usados aquí son FIXTURES SOLO DE PRUEBA.
"""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from db.database import get_connection, init_db
from db.services.agenda import (
    AgendaError,
    cancelar_cita,
    confirmar_cita,
    create_cliente,
    evaluar_solicitud_cita,
    list_citas_jornada,
    minutos_a_hhmm,
    obtener_cita_detalle,
    obtener_contexto_jornada,
    resumen_agenda_dia,
    validar_asignacion_manual,
)
from db.services.configuracion import (
    create_buffer,
    list_procedimientos,
    update_cabina,
    update_parametros,
    update_procedimiento,
)
from ui.components.gantt_agenda import construir_gantt_agenda


class TestPhase3Agenda(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_phase3.db"
        init_db(self.db_path)

        # Configurar parámetros de prueba (jornada 08:00–12:00 = 240 min, buffer 10:00–10:30)
        update_parametros(
            apertura="08:00",
            cierre="12:00",
            k=1.0,
            delta=5.0,
            tau=10.0,
            grilla_g=5,
            db_path=self.db_path,
        )
        create_buffer(
            hora_inicio="10:00",
            hora_fin="10:30",
            etiqueta="[TEST] Pausa activa",
            db_path=self.db_path,
        )
        update_cabina(1, nombre="Cabina 1", colaboradora="Ana", db_path=self.db_path)
        update_cabina(2, nombre="Cabina 2", colaboradora="Laura", db_path=self.db_path)
        update_cabina(3, nombre="Cabina 3", colaboradora="Sofía", db_path=self.db_path)

        # Completar dos procedimientos: uno con láser y uno sin láser
        procs = list_procedimientos(db_path=self.db_path)
        self.proc_laser = next(p for p in procs if p["requiere_maquina"])
        self.proc_sin_laser = next(p for p in procs if not p["requiere_maquina"])

        # Ajustar a duraciones limpias solo para pruebas
        update_procedimiento(
            self.proc_laser["id"],
            nombre=self.proc_laser["nombre"],
            categoria=self.proc_laser["categoria"],
            mu=20.0,
            sigma=0.0,
            rho=5.0,  # Δ láser = 5 + 20 + 0 + 5 = 30 min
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
            rho=5.0,  # Δ sin láser = 5 + 25 + 0 = 30 min
            requiere_maquina=False,
            activo=True,
            db_path=self.db_path,
        )
        self.cliente = create_cliente("María Prueba", "3100000000", self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_flujo_completo_recomendada_alternativa_y_trazabilidad(self) -> None:
        fecha = "2026-12-10"
        ev1 = evaluar_solicitud_cita(
            fecha_iso=fecha,
            procedimiento_id=self.proc_laser["id"],
            db_path=self.db_path,
        )
        self.assertTrue(ev1.resultado_motor.disponible)
        rec1 = ev1.resultado_motor.recomendada
        assert rec1 is not None
        self.assertEqual(rec1.s_n, 150)  # 10:30 (Best-Fit: hueco [150,240) sobrante 60 vs [0,120) sobrante 90)
        self.assertEqual(rec1.c_n, 1)
        self.assertEqual(rec1.delta_reservado, 30)

        cita1 = confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_laser["id"],
            s_n=rec1.s_n,
            c_n=rec1.c_n,
            origen="recomendada",
            registro_decision=ev1.resultado_motor.registro_decision.a_dict(),
            db_path=self.db_path,
        )
        self.assertEqual(cita1["hora_inicio"], "10:30")
        self.assertEqual(cita1["hora_fin"], "11:00")
        self.assertEqual(cita1["origen"], "recomendada")
        self.assertIn("bloque", cita1["registro_decision"])

        # Segunda solicitud láser: no puede solapar [0, 30) en ninguna cabina
        ev2 = evaluar_solicitud_cita(
            fecha_iso=fecha,
            procedimiento_id=self.proc_laser["id"],
            db_path=self.db_path,
        )
        self.assertTrue(ev2.resultado_motor.disponible)
        assert ev2.resultado_motor.recomendada is not None
        self.assertGreaterEqual(ev2.resultado_motor.recomendada.s_n, 30)
        self.assertTrue(len(ev2.resultado_motor.alternativas) >= 1)

        # Confirmar la primera alternativa
        alt = ev2.resultado_motor.alternativas[0]
        cita2 = confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_laser["id"],
            s_n=alt.s_n,
            c_n=alt.c_n,
            origen="alternativa",
            registro_decision=ev2.resultado_motor.registro_decision.a_dict(),
            db_path=self.db_path,
        )
        self.assertEqual(cita2["origen"], "alternativa")

        # Resumen de KPIs
        resumen = resumen_agenda_dia(fecha, self.db_path)
        self.assertEqual(resumen["total_citas"], 2)
        self.assertEqual(resumen["citas_laser"], 2)
        self.assertEqual(resumen["minutos_laser"], 60)

    def test_override_manual_valido_e_invalido_en_restricciones_1_a_5(self) -> None:
        fecha = "2026-12-11"
        # Agendar cita láser en Cabina 1 [08:00, 08:30)
        confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_laser["id"],
            s_n=0,
            c_n=1,
            origen="manual",
            justificacion_manual="Primera cita",
            db_path=self.db_path,
        )

        # Violación Restricción 1: solapamiento en Cabina 1 (08:15)
        f1, _, _ = validar_asignacion_manual(
            fecha_iso=fecha,
            procedimiento_id=self.proc_sin_laser["id"],
            hora_inicio_hhmm="08:15",
            cabina_id=1,
            db_path=self.db_path,
        )
        self.assertFalse(f1.factible)
        self.assertTrue(any("Restricción 1" in v for v in f1.violaciones))

        # Violación Restricción 2: láser simultáneo en Cabina 2 (08:00)
        f2, _, _ = validar_asignacion_manual(
            fecha_iso=fecha,
            procedimiento_id=self.proc_laser["id"],
            hora_inicio_hhmm="08:00",
            cabina_id=2,
            db_path=self.db_path,
        )
        self.assertFalse(f2.factible)
        self.assertTrue(any("Restricción 2" in v for v in f2.violaciones))
        with self.assertRaises(AgendaError):
            confirmar_cita(
                fecha_iso=fecha,
                cliente_id=self.cliente["id"],
                procedimiento_id=self.proc_laser["id"],
                s_n=0,
                c_n=2,
                origen="manual",
                db_path=self.db_path,
            )

        # Violación Restricción 3: solapamiento con buffer 10:00–10:30 (inicio 09:45, dura 30 -> 10:15)
        f3, _, _ = validar_asignacion_manual(
            fecha_iso=fecha,
            procedimiento_id=self.proc_sin_laser["id"],
            hora_inicio_hhmm="09:45",
            cabina_id=2,
            db_path=self.db_path,
        )
        self.assertFalse(f3.factible)
        self.assertTrue(any("Restricción 3" in v for v in f3.violaciones))

        # Violación Restricción 5: excede cierre 12:00 (inicio 11:45, dura 30 -> 12:15)
        f5, _, _ = validar_asignacion_manual(
            fecha_iso=fecha,
            procedimiento_id=self.proc_sin_laser["id"],
            hora_inicio_hhmm="11:45",
            cabina_id=2,
            db_path=self.db_path,
        )
        self.assertFalse(f5.factible)
        self.assertTrue(any("Restricción 5" in v for v in f5.violaciones))

        # Override manual VÁLIDO: servicio SIN láser a las 08:00 en Cabina 2 (no usa máquina)
        f_ok, _, s_ok = validar_asignacion_manual(
            fecha_iso=fecha,
            procedimiento_id=self.proc_sin_laser["id"],
            hora_inicio_hhmm="08:00",
            cabina_id=2,
            db_path=self.db_path,
        )
        self.assertTrue(f_ok.factible)
        cita_m = confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_sin_laser["id"],
            s_n=s_ok,
            c_n=2,
            origen="manual",
            justificacion_manual="Cliente solicitó Cabina 2 con Laura",
            db_path=self.db_path,
        )
        self.assertEqual(cita_m["origen"], "manual")
        self.assertEqual(
            cita_m["registro_decision"]["justificacion_manual"],
            "Cliente solicitó Cabina 2 con Laura",
        )

    def test_cancelacion_logica_libera_cabina_y_maquina_y_conserva_historial(self) -> None:
        fecha = "2026-12-12"
        cita = confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_laser["id"],
            s_n=0,
            c_n=1,
            origen="recomendada",
            db_path=self.db_path,
        )

        # Cancelar cita
        cancelada = cancelar_cita(cita["id"], motivo="Cambio de planes", db_path=self.db_path)
        self.assertEqual(cancelada["estado"], "cancelada")
        self.assertEqual(cancelada["registro_decision"]["motivo_cancelacion"], "Cambio de planes")

        # Confirmadas = 0, pero con incluir_canceladas=True sigue existiendo el historial
        self.assertEqual(len(list_citas_jornada(fecha, incluir_canceladas=False, db_path=self.db_path)), 0)
        self.assertEqual(len(list_citas_jornada(fecha, incluir_canceladas=True, db_path=self.db_path)), 1)
        self.assertIsNotNone(obtener_cita_detalle(cita["id"], self.db_path))

        # La franja [08:00, 08:30) en Cabina 1 (y máquina láser) vuelve a estar disponible
        ev = evaluar_solicitud_cita(
            fecha_iso=fecha,
            procedimiento_id=self.proc_laser["id"],
            db_path=self.db_path,
        )
        self.assertTrue(ev.resultado_motor.disponible)
        assert ev.resultado_motor.recomendada is not None
        self.assertEqual(ev.resultado_motor.recomendada.s_n, 150)
        self.assertEqual(ev.resultado_motor.recomendada.c_n, 1)

    def test_sin_disponibilidad_sugiere_proximos_dias(self) -> None:
        # Reducir jornada a 60 min sin buffer para llenar rápido 2026-12-14
        fecha = "2026-12-14"
        # Llenar ventana 08:00–09:00 en las 3 cabinas con 2 citas de 30 min por cabina
        for cab in (1, 2, 3):
            for s_n in (0, 30):
                confirmar_cita(
                    fecha_iso=fecha,
                    cliente_id=self.cliente["id"],
                    procedimiento_id=self.proc_sin_laser["id"],
                    s_n=s_n,
                    c_n=cab,
                    origen="manual",
                    db_path=self.db_path,
                )

        # Buscar en ventana 08:00–09:00: el 2026-12-14 está lleno -> debe sugerir 2026-12-15 en adelante
        ev = evaluar_solicitud_cita(
            fecha_iso=fecha,
            procedimiento_id=self.proc_sin_laser["id"],
            ventana_inicio_hhmm="08:00",
            ventana_fin_hhmm="09:00",
            max_sugerencias_dias=3,
            db_path=self.db_path,
        )
        self.assertFalse(ev.resultado_motor.disponible)
        self.assertEqual(len(ev.sugerencias_proximos_dias), 3)
        self.assertEqual(ev.sugerencias_proximos_dias[0]["fecha"], "2026-12-15")
        self.assertEqual(ev.sugerencias_proximos_dias[0]["hora_inicio"], "08:00")

    def test_jornada_congela_snapshot_de_parametros_al_confirmar_primera_cita(self) -> None:
        fecha = "2026-12-16"
        confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_laser["id"],
            s_n=0,
            c_n=1,
            origen="recomendada",
            db_path=self.db_path,
        )
        ctx_antes = obtener_contexto_jornada(fecha, self.db_path)
        self.assertTrue(ctx_antes["usa_snapshot_congelado"])
        version_snapshot = ctx_antes["parametros"]["version"]

        # Cambiar parámetros globales después: se crea nueva versión en parametros_config
        update_parametros(apertura="08:00", cierre="14:00", delta=15.0, db_path=self.db_path)

        # La jornada ya creada conserva su snapshot original (delta=5.0, cierre=12:00)
        ctx_despues = obtener_contexto_jornada(fecha, self.db_path)
        self.assertEqual(ctx_despues["parametros"]["version"], version_snapshot)
        self.assertEqual(ctx_despues["parametros"]["delta"], 5.0)
        self.assertEqual(ctx_despues["parametros"]["cierre"], "12:00")

        # Pero un día nuevo sin jornada toma la nueva configuración activa (delta=15.0, cierre=14:00)
        ctx_nuevo_dia = obtener_contexto_jornada("2026-12-17", self.db_path)
        self.assertFalse(ctx_nuevo_dia["usa_snapshot_congelado"])
        self.assertEqual(ctx_nuevo_dia["parametros"]["delta"], 15.0)
        self.assertEqual(ctx_nuevo_dia["parametros"]["cierre"], "14:00")

    def test_jornada_cerrada_rechaza_nuevas_citas_y_cancelaciones(self) -> None:
        fecha = "2026-12-18"
        cita = confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_sin_laser["id"],
            s_n=0,
            c_n=1,
            origen="recomendada",
            db_path=self.db_path,
        )
        conn = get_connection(self.db_path)
        try:
            conn.execute("UPDATE jornada SET estado = 'cerrada' WHERE fecha = ?", (fecha,))
            conn.commit()
        finally:
            conn.close()

        with self.assertRaises(AgendaError):
            evaluar_solicitud_cita(
                fecha_iso=fecha,
                procedimiento_id=self.proc_sin_laser["id"],
                db_path=self.db_path,
            )
        with self.assertRaises(AgendaError):
            cancelar_cita(cita["id"], db_path=self.db_path)

    def test_construccion_gantt_plotly_cabinas_y_maquina_laser(self) -> None:
        fecha = "2026-12-19"
        confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_laser["id"],
            s_n=0,
            c_n=1,
            origen="recomendada",
            db_path=self.db_path,
        )
        confirmar_cita(
            fecha_iso=fecha,
            cliente_id=self.cliente["id"],
            procedimiento_id=self.proc_sin_laser["id"],
            s_n=0,
            c_n=2,
            origen="manual",
            db_path=self.db_path,
        )

        ctx = obtener_contexto_jornada(fecha, self.db_path)
        citas = list_citas_jornada(fecha, incluir_canceladas=False, db_path=self.db_path)
        fig = construir_gantt_agenda(
            citas=citas,
            buffers=ctx["buffers"],
            cabinas=ctx["cabinas"],
            apertura_str=ctx["parametros"]["apertura"],
            duracion_T=ctx["duracion_T"],
            fecha_col=ctx["fecha_col"],
            candidata_preview={
                "s_n": 30,
                "c_n": 3,
                "delta_reservado": 30,
                "requiere_maquina": True,
                "procedimiento_nombre": self.proc_laser["nombre"],
                "etiqueta": "Recomendada",
            },
        )
        # Verificar que hay trazas para cabinas, máquina láser, buffers y previsualización
        self.assertGreaterEqual(len(fig.data), 8)
        categorias = list(fig.layout.yaxis.categoryarray)
        self.assertEqual(len(categorias), 4)
        self.assertTrue(any("Máquina Láser" in c for c in categorias))
        self.assertEqual(minutos_a_hhmm(0, "08:00"), "08:00")
        self.assertEqual(minutos_a_hhmm(95, "08:00"), "09:35")


if __name__ == "__main__":
    unittest.main()
