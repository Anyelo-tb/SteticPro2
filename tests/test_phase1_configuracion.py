"""Pruebas de Fase 1: servicios de configuración, validaciones, Δ en vivo, versionado y completitud.

Nota: todos los valores numéricos usados en este archivo son FIXTURES SOLO DE PRUEBA
(no representan parámetros reales del negocio).
"""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from db.database import get_connection, init_db, now_bogota_iso
from db.services.configuracion import (
    ConfiguracionError,
    calcular_delta_preview,
    create_buffer,
    create_procedimiento,
    delete_buffer,
    evaluar_completitud,
    get_active_parametros,
    list_buffers,
    list_cabinas,
    list_procedimientos,
    set_procedimiento_activo,
    update_buffer,
    update_cabina,
    update_parametros,
    update_procedimiento,
)


class TestPhase1Configuracion(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test_phase1.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_estado_inicial_bloquea_agendar_y_evaluar(self) -> None:
        estado = evaluar_completitud(self.db_path)
        self.assertFalse(estado.listo_para_agendar)
        self.assertFalse(estado.listo_para_evaluar)
        self.assertEqual(estado.procedimientos_activos_total, 9)
        self.assertEqual(len(estado.procedimientos_completos), 0)
        self.assertEqual(len(estado.procedimientos_incompletos), 9)
        self.assertEqual(len(estado.faltantes_globales_agendar), 5)
        self.assertEqual(len(estado.faltantes_globales_evaluar), 4)

    def test_validaciones_parametros_globales(self) -> None:
        # Formato de hora inválido
        with self.assertRaises(ConfiguracionError):
            update_parametros(apertura="8:00", cierre="18:00", db_path=self.db_path)
        with self.assertRaises(ConfiguracionError):
            update_parametros(apertura="25:00", cierre="18:00", db_path=self.db_path)

        # Cierre <= apertura
        with self.assertRaises(ConfiguracionError):
            update_parametros(apertura="18:00", cierre="08:00", db_path=self.db_path)
        with self.assertRaises(ConfiguracionError):
            update_parametros(apertura="08:00", cierre="08:00", db_path=self.db_path)

        # Valores negativos / grilla inválida
        with self.assertRaises(ConfiguracionError):
            update_parametros(k=-0.5, db_path=self.db_path)
        with self.assertRaises(ConfiguracionError):
            update_parametros(delta=-1.0, db_path=self.db_path)
        with self.assertRaises(ConfiguracionError):
            update_parametros(tau=-2.0, db_path=self.db_path)
        with self.assertRaises(ConfiguracionError):
            update_parametros(grilla_g=0, db_path=self.db_path)
        with self.assertRaises(ConfiguracionError):
            update_parametros(w1=0.0, w2=0.0, w3=0.0, db_path=self.db_path)

    def test_guardado_parcial_preserva_null_sin_inventar_defaults(self) -> None:
        res = update_parametros(
            apertura="08:00",
            cierre="18:00",
            db_path=self.db_path,
        )
        self.assertEqual(res["apertura"], "08:00")
        self.assertEqual(res["cierre"], "18:00")
        self.assertEqual(res["duracion_jornada_T"], 600)
        for campo in ("k", "delta", "tau", "grilla_g", "w1", "w2", "w3"):
            self.assertIsNone(res[campo])

    def test_buffers_crud_y_validaciones(self) -> None:
        # Sin horario no se pueden crear buffers
        with self.assertRaises(ConfiguracionError):
            create_buffer(
                hora_inicio="12:00",
                hora_fin="13:00",
                etiqueta="Almuerzo",
                db_path=self.db_path,
            )

        update_parametros(apertura="08:00", cierre="18:00", db_path=self.db_path)

        # Fuera de jornada
        with self.assertRaises(ConfiguracionError):
            create_buffer(
                hora_inicio="07:30",
                hora_fin="08:30",
                etiqueta="Temprano",
                db_path=self.db_path,
            )
        # Fin <= inicio
        with self.assertRaises(ConfiguracionError):
            create_buffer(
                hora_inicio="13:00",
                hora_fin="12:00",
                etiqueta="Invertido",
                db_path=self.db_path,
            )

        b1 = create_buffer(
            hora_inicio="12:00",
            hora_fin="13:00",
            etiqueta="Almuerzo",
            db_path=self.db_path,
        )
        # Solapamiento parcial rechazado
        with self.assertRaises(ConfiguracionError):
            create_buffer(
                hora_inicio="12:30",
                hora_fin="13:30",
                etiqueta="Choque",
                db_path=self.db_path,
            )
        # Buffer adyacente permitido
        b2 = create_buffer(
            hora_inicio="13:00",
            hora_fin="13:30",
            etiqueta="Desinfección",
            db_path=self.db_path,
        )

        lista = list_buffers(self.db_path)
        self.assertEqual(len(lista), 2)
        self.assertEqual(lista[0]["inicio_desde_apertura"], 240)
        self.assertEqual(lista[0]["duracion_min"], 60)

        # No permitir acortar cierre si deja un buffer afuera
        with self.assertRaises(ConfiguracionError):
            update_parametros(apertura="08:00", cierre="13:15", db_path=self.db_path)

        # Editar y eliminar
        update_buffer(
            b2["id"],
            hora_inicio="15:00",
            hora_fin="15:15",
            etiqueta="Pausa activa",
            db_path=self.db_path,
        )
        delete_buffer(b1["id"], db_path=self.db_path)
        lista_final = list_buffers(self.db_path)
        self.assertEqual(len(lista_final), 1)
        self.assertEqual(lista_final[0]["etiqueta"], "Pausa activa")

    def test_calculo_delta_preview_con_y_sin_maquina_y_ceil(self) -> None:
        # Fixture de prueba: con máquina -> 5 + 20 + 1.5*3.1 + 5 = 34.65 -> ceil = 35
        con_maq = calcular_delta_preview(
            mu=20.0,
            sigma=3.1,
            rho=5.0,
            requiere_maquina=True,
            k=1.5,
            delta=5.0,
        )
        self.assertTrue(con_maq.calculable)
        self.assertAlmostEqual(con_maq.delta_exacto, 34.65, places=6)
        self.assertEqual(con_maq.delta_redondeado, 35)

        # Fixture de prueba: sin máquina -> delta no se exige ni se suma
        sin_maq = calcular_delta_preview(
            mu=45.0,
            sigma=4.0,
            rho=10.0,
            requiere_maquina=False,
            k=1.0,
            delta=None,
        )
        self.assertTrue(sin_maq.calculable)
        self.assertAlmostEqual(sin_maq.delta_exacto, 59.0, places=6)
        self.assertEqual(sin_maq.delta_redondeado, 59)

        # Faltantes reportados cuando falta sigma o delta en láser
        incompleto = calcular_delta_preview(
            mu=10.0,
            sigma=None,
            rho=5.0,
            requiere_maquina=True,
            k=1.0,
            delta=None,
        )
        self.assertFalse(incompleto.calculable)
        self.assertEqual(incompleto.faltantes, ("σ", "δ"))

    def test_procedimientos_crud_y_desactivacion_conserva_historial(self) -> None:
        nuevo = create_procedimiento(
            nombre="Hydrafacial individual",
            categoria="Tratamientos faciales",
            mu=45.0,
            sigma=5.0,
            rho=10.0,
            requiere_maquina=False,
            db_path=self.db_path,
        )
        self.assertEqual(nuevo["nombre"], "Hydrafacial individual")

        # Nombre duplicado rechazado
        with self.assertRaises(ConfiguracionError):
            create_procedimiento(
                nombre="Hydrafacial individual",
                categoria="Tratamientos faciales",
                mu=40.0,
                db_path=self.db_path,
            )

        # Desactivar no elimina el registro
        set_procedimiento_activo(nuevo["id"], False, db_path=self.db_path)
        todos = list_procedimientos(solo_activos=False, db_path=self.db_path)
        activos = list_procedimientos(solo_activos=True, db_path=self.db_path)
        self.assertEqual(len(todos), 10)
        self.assertEqual(len(activos), 9)

    def test_desbloqueo_progresivo_completitud(self) -> None:
        # 1. Definir globales de agendamiento (fixture de prueba)
        update_parametros(
            apertura="08:00",
            cierre="18:00",
            k=1.0,
            delta=5.0,
            grilla_g=5,
            db_path=self.db_path,
        )
        # Sigue bloqueado porque ningún procedimiento tiene sigma y rho
        est1 = evaluar_completitud(self.db_path)
        self.assertFalse(est1.listo_para_agendar)
        self.assertEqual(est1.faltantes_globales_agendar, ())

        # 2. Completar 1 procedimiento -> habilita agendar, sigue bloqueando evaluar
        procs = list_procedimientos(db_path=self.db_path)
        p0 = procs[0]
        update_procedimiento(
            p0["id"],
            nombre=p0["nombre"],
            categoria=p0["categoria"],
            mu=p0["mu"],
            sigma=3.0,
            rho=5.0,
            requiere_maquina=p0["requiere_maquina"],
            activo=True,
            db_path=self.db_path,
        )
        est2 = evaluar_completitud(self.db_path)
        self.assertTrue(est2.listo_para_agendar)
        self.assertFalse(est2.listo_para_evaluar)
        self.assertEqual(len(est2.procedimientos_completos), 1)
        self.assertEqual(len(est2.procedimientos_incompletos), 8)

        # 3. Completar tau y w1..w3 -> habilita evaluar
        update_parametros(
            apertura="08:00",
            cierre="18:00",
            k=1.0,
            delta=5.0,
            tau=10.0,
            grilla_g=5,
            w1=0.5,
            w2=0.3,
            w3=0.2,
            db_path=self.db_path,
        )
        est3 = evaluar_completitud(self.db_path)
        self.assertTrue(est3.listo_para_agendar)
        self.assertTrue(est3.listo_para_evaluar)

    def test_versionado_preserva_snapshot_si_existe_jornada(self) -> None:
        v1 = update_parametros(
            apertura="08:00",
            cierre="18:00",
            k=1.0,
            delta=5.0,
            grilla_g=5,
            db_path=self.db_path,
        )
        self.assertEqual(v1["version"], 1)
        create_buffer(
            hora_inicio="12:00",
            hora_fin="13:00",
            etiqueta="Almuerzo",
            db_path=self.db_path,
        )

        # Simular una jornada que referencia el snapshot v1
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                """
                INSERT INTO jornada (fecha, estado, es_sintetica, parametros_snapshot_id, creado_en)
                VALUES ('2026-12-04', 'abierta', 0, ?, ?)
                """,
                (v1["id"], now_bogota_iso()),
            )
            conn.commit()
        finally:
            conn.close()

        # Al modificar parámetros ahora, debe crearse versión 2 y conservar v1 intacta
        v2 = update_parametros(
            apertura="08:00",
            cierre="18:00",
            k=1.5,
            delta=5.0,
            grilla_g=5,
            db_path=self.db_path,
        )
        self.assertEqual(v2["version"], 2)
        self.assertNotEqual(v2["id"], v1["id"])
        self.assertEqual(v2["k"], 1.5)

        # Los buffers deben haberse clonado a v2 y conservado en v1
        bufs_v2 = list_buffers(self.db_path)
        self.assertEqual(len(bufs_v2), 1)
        self.assertEqual(bufs_v2[0]["parametros_config_id"], v2["id"])

        conn = get_connection(self.db_path)
        try:
            v1_row = conn.execute(
                "SELECT k, activo FROM parametros_config WHERE id = ?", (v1["id"],)
            ).fetchone()
            bufs_v1 = conn.execute(
                "SELECT COUNT(*) FROM bloque_buffer WHERE parametros_config_id = ?",
                (v1["id"],),
            ).fetchone()[0]
        finally:
            conn.close()

        self.assertEqual(v1_row["k"], 1.0)
        self.assertEqual(v1_row["activo"], 0)
        self.assertEqual(bufs_v1, 1)

    def test_cabinas_edicion_y_validacion(self) -> None:
        cab = update_cabina(
            1, nombre="Cabina 1 — Principal", colaboradora="Ana María", db_path=self.db_path
        )
        self.assertEqual(cab["colaboradora"], "Ana María")

        # Vaciar colaboradora vuelve a NULL
        cab2 = update_cabina(
            1, nombre="Cabina 1", colaboradora="   ", db_path=self.db_path
        )
        self.assertIsNone(cab2["colaboradora"])

        with self.assertRaises(ConfiguracionError):
            update_cabina(4, nombre="Cabina 4", colaboradora=None, db_path=self.db_path)

        self.assertEqual(len(list_cabinas(self.db_path)), 3)


if __name__ == "__main__":
    unittest.main()
