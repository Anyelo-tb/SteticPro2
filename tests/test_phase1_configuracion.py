"""Pruebas automatizadas de la Fase 1 (Configuración, validaciones, versionado y completitud)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from db.database import get_connection, init_db
from db.services.configuracion import (
    ValidationError,
    actualizar_buffer,
    actualizar_cabina,
    actualizar_parametros_globales,
    actualizar_procedimiento,
    agregar_buffer,
    calcular_preview_delta,
    cambiar_estado_procedimiento,
    crear_procedimiento,
    eliminar_buffer,
    evaluar_completitud,
    hay_jornadas_abiertas_con_citas,
    listar_buffers,
    listar_cabinas,
    listar_procedimientos,
    normalizar_hhmm,
    obtener_parametros_actuales,
)


class TestPhase1Configuracion(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_steticpro_f1.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_estado_inicial_bloquea_agendar_y_evaluar(self) -> None:
        with get_connection(self.db_path) as conn:
            estado = evaluar_completitud(conn)

        self.assertFalse(estado["puede_agendar"])
        self.assertFalse(estado["puede_evaluar"])
        campos_ag = {f["campo"] for f in estado["faltantes_agendar"]}
        self.assertEqual(
            campos_ag,
            {"apertura", "cierre", "k", "grilla_g", "delta", "procedimientos"},
        )
        campos_ev = {f["campo"] for f in estado["faltantes_evaluar"]}
        self.assertTrue({"tau", "w1", "w2", "w3"}.issubset(campos_ev))
        self.assertEqual(len(estado["procedimientos_incompletos"]), 9)
        self.assertEqual(len(estado["procedimientos_listos"]), 0)

    def test_normalizar_hhmm_y_validaciones_globales(self) -> None:
        self.assertEqual(normalizar_hhmm("8:05"), "08:05")
        self.assertEqual(normalizar_hhmm("18:30"), "18:30")
        self.assertIsNone(normalizar_hhmm("   "))

        with self.assertRaises(ValidationError):
            normalizar_hhmm("25:00")
        with self.assertRaises(ValidationError):
            normalizar_hhmm("08:60")
        with self.assertRaises(ValidationError):
            normalizar_hhmm("8am")

        with get_connection(self.db_path) as conn:
            # Cierre <= apertura
            with self.assertRaises(ValidationError):
                actualizar_parametros_globales(
                    conn,
                    apertura="18:00",
                    cierre="08:00",
                    k=None,
                    delta=None,
                    tau=None,
                    grilla_g=None,
                    w1=None,
                    w2=None,
                    w3=None,
                )
            # Valores negativos prohibidos
            with self.assertRaises(ValidationError):
                actualizar_parametros_globales(
                    conn,
                    apertura="08:00",
                    cierre="18:00",
                    k=-0.5,
                    delta=None,
                    tau=None,
                    grilla_g=None,
                    w1=None,
                    w2=None,
                    w3=None,
                )
            # Grilla debe ser entero > 0 y <= T
            with self.assertRaises(ValidationError):
                actualizar_parametros_globales(
                    conn,
                    apertura="08:00",
                    cierre="09:00",
                    k=1.0,
                    delta=5.0,
                    tau=10.0,
                    grilla_g=90,
                    w1=None,
                    w2=None,
                    w3=None,
                )

    def test_desbloqueo_progresivo_agendar_y_evaluar(self) -> None:
        with get_connection(self.db_path) as conn:
            # 1. Definir parámetros globales de agendamiento (dejar tau y pesos en None)
            params = actualizar_parametros_globales(
                conn,
                apertura="08:00",
                cierre="18:00",
                k=1.5,
                delta=5.0,
                tau=None,
                grilla_g=5,
                w1=None,
                w2=None,
                w3=None,
            )
            self.assertEqual(params["duracion_jornada_T"], 600)
            estado = evaluar_completitud(conn)
            # Sigue bloqueado porque ningún procedimiento tiene sigma y rho
            self.assertFalse(estado["puede_agendar"])
            self.assertEqual(
                [f["campo"] for f in estado["faltantes_agendar"]],
                ["procedimientos"],
            )

            # 2. Completar sigma y rho en un procedimiento (fixture solo de prueba)
            procs = listar_procedimientos(conn)
            primero = procs[0]
            actualizar_procedimiento(
                conn,
                primero["id"],
                nombre=primero["nombre"],
                categoria=primero["categoria"],
                mu=primero["mu"],
                sigma=2.0,
                rho=3.0,
                requiere_maquina=primero["requiere_maquina"],
                activo=True,
            )
            estado = evaluar_completitud(conn)
            self.assertTrue(estado["puede_agendar"])
            self.assertFalse(estado["puede_evaluar"])
            self.assertEqual(len(estado["procedimientos_listos"]), 1)
            self.assertEqual(len(estado["procedimientos_incompletos"]), 8)

            # 3. Pesos todos en 0 no desbloquean evaluación
            actualizar_parametros_globales(
                conn,
                apertura="08:00",
                cierre="18:00",
                k=1.5,
                delta=5.0,
                tau=10.0,
                grilla_g=5,
                w1=0.0,
                w2=0.0,
                w3=0.0,
            )
            estado = evaluar_completitud(conn)
            self.assertFalse(estado["puede_evaluar"])

            # 4. Pesos válidos desbloquean evaluación
            actualizar_parametros_globales(
                conn,
                apertura="08:00",
                cierre="18:00",
                k=1.5,
                delta=5.0,
                tau=10.0,
                grilla_g=5,
                w1=0.5,
                w2=0.3,
                w3=0.2,
            )
            estado = evaluar_completitud(conn)
            self.assertTrue(estado["puede_agendar"])
            self.assertTrue(estado["puede_evaluar"])

    def test_delta_no_es_obligatorio_si_no_hay_procedimientos_laser_activos(self) -> None:
        with get_connection(self.db_path) as conn:
            for p in listar_procedimientos(conn):
                if p["requiere_maquina"]:
                    cambiar_estado_procedimiento(conn, p["id"], False)
                else:
                    actualizar_procedimiento(
                        conn,
                        p["id"],
                        nombre=p["nombre"],
                        categoria=p["categoria"],
                        mu=p["mu"],
                        sigma=2.0,
                        rho=5.0,
                        requiere_maquina=False,
                        activo=True,
                    )
            actualizar_parametros_globales(
                conn,
                apertura="08:00",
                cierre="18:00",
                k=1.0,
                delta=None,
                tau=None,
                grilla_g=5,
                w1=None,
                w2=None,
                w3=None,
            )
            estado = evaluar_completitud(conn)
            self.assertTrue(estado["puede_agendar"])

    def test_preview_delta_exacto_y_redondeado_ceil(self) -> None:
        # Caso con máquina láser (m=1): 3 + 20 + 1.25*3.5 + 4 = 31.375 -> ceil = 32
        prev_laser = calcular_preview_delta(
            {"mu": 20.0, "sigma": 3.5, "rho": 3.0, "requiere_maquina": True},
            {"k": 1.25, "delta": 4.0},
        )
        self.assertTrue(prev_laser["calculable"])
        self.assertAlmostEqual(prev_laser["delta_exacto"], 31.375)
        self.assertEqual(prev_laser["delta_redondeado"], 32)
        self.assertEqual(prev_laser["desglose"]["m_por_delta"], 4.0)

        # Caso sin máquina láser (m=0): no requiere delta
        prev_sin_laser = calcular_preview_delta(
            {"mu": 45.0, "sigma": 4.0, "rho": 5.0, "requiere_maquina": False},
            {"k": 1.0, "delta": None},
        )
        self.assertTrue(prev_sin_laser["calculable"])
        self.assertEqual(prev_sin_laser["delta_exacto"], 54.0)
        self.assertEqual(prev_sin_laser["delta_redondeado"], 54)
        self.assertEqual(prev_sin_laser["desglose"]["m_por_delta"], 0.0)

        # Caso incompleto: informa exactamente qué falta
        prev_inc = calcular_preview_delta(
            {"mu": 10.0, "sigma": None, "rho": None, "requiere_maquina": True},
            {"k": None, "delta": None},
        )
        self.assertFalse(prev_inc["calculable"])
        self.assertEqual(len(prev_inc["faltantes"]), 4)

    def test_buffers_crud_y_validaciones(self) -> None:
        with get_connection(self.db_path) as conn:
            actualizar_parametros_globales(
                conn,
                apertura="08:00",
                cierre="18:00",
                k=None,
                delta=None,
                tau=None,
                grilla_g=None,
                w1=None,
                w2=None,
                w3=None,
            )
            b1 = agregar_buffer(
                conn, hora_inicio="12:00", hora_fin="13:00", etiqueta="Almuerzo"
            )
            self.assertEqual(b1["duracion_min"], 60)

            # Solapamiento rechazado
            with self.assertRaises(ValidationError):
                agregar_buffer(
                    conn, hora_inicio="12:30", hora_fin="13:30", etiqueta="Solapado"
                )
            # Fuera de jornada rechazado
            with self.assertRaises(ValidationError):
                agregar_buffer(
                    conn, hora_inicio="07:30", hora_fin="08:00", etiqueta="Muy temprano"
                )
            # No se puede mover cierre antes del fin de un buffer existente
            with self.assertRaises(ValidationError):
                actualizar_parametros_globales(
                    conn,
                    apertura="08:00",
                    cierre="12:30",
                    k=None,
                    delta=None,
                    tau=None,
                    grilla_g=None,
                    w1=None,
                    w2=None,
                    w3=None,
                )

            # Editar y eliminar funcionan
            b1_edit = actualizar_buffer(
                conn, b1["id"], hora_inicio="12:15", hora_fin="13:15", etiqueta="Almuerzo equipo"
            )
            self.assertEqual(b1_edit["hora_inicio"], "12:15")
            eliminar_buffer(conn, b1["id"])
            self.assertEqual(len(listar_buffers(conn)), 0)

    def test_versionado_protege_snapshots_de_jornadas_existentes(self) -> None:
        with get_connection(self.db_path) as conn:
            actualizar_parametros_globales(
                conn,
                apertura="08:00",
                cierre="18:00",
                k=1.0,
                delta=5.0,
                tau=10.0,
                grilla_g=5,
                w1=0.4,
                w2=0.3,
                w3=0.3,
            )
            b_v1 = agregar_buffer(
                conn, hora_inicio="12:00", hora_fin="13:00", etiqueta="Almuerzo"
            )
            p_v1 = obtener_parametros_actuales(conn)
            self.assertEqual(p_v1["version"], 1)

            # Crear una jornada referenciando el snapshot v1 y una cita confirmada
            cur_j = conn.execute(
                """
                INSERT INTO jornadas (fecha, estado, es_sintetica, parametros_snapshot_id, creado_en)
                VALUES ('2026-12-04', 'abierta', 0, ?, '2026-12-04T08:00:00-05:00')
                """,
                (p_v1["id"],),
            )
            jornada_id = cur_j.lastrowid
            cur_cli = conn.execute(
                "INSERT INTO clientes (nombre, telefono, creado_en) VALUES ('Cliente Prueba', NULL, '2026-12-04T08:00:00-05:00')"
            )
            proc_id = listar_procedimientos(conn)[0]["id"]
            conn.execute(
                """
                INSERT INTO citas (
                    jornada_id, cliente_id, procedimiento_id, s_n, c_n,
                    delta_reservado, estado, origen, creado_en
                ) VALUES (?, ?, ?, 0, 1, 20, 'confirmada', 'recomendada', '2026-12-04T08:00:00-05:00')
                """,
                (jornada_id, cur_cli.lastrowid, proc_id),
            )
            conn.commit()

            # Detección de jornadas abiertas con citas confirmadas
            activas = hay_jornadas_abiertas_con_citas(conn)
            self.assertEqual(len(activas), 1)
            self.assertEqual(activas[0]["citas_confirmadas"], 1)

            # Modificar parámetros debe crear versión 2 sin tocar versión 1
            p_v2 = actualizar_parametros_globales(
                conn,
                apertura="08:00",
                cierre="19:00",
                k=1.5,
                delta=5.0,
                tau=10.0,
                grilla_g=5,
                w1=0.4,
                w2=0.3,
                w3=0.3,
            )
            self.assertEqual(p_v2["version"], 2)
            self.assertEqual(p_v2["cierre"], "19:00")
            self.assertEqual(len(p_v2["buffers"]), 1)

            # Verificar que v1 y su buffer siguen intactos
            v1_db = conn.execute(
                "SELECT * FROM parametros_config WHERE version = 1"
            ).fetchone()
            self.assertEqual(v1_db["cierre"], "18:00")
            self.assertEqual(v1_db["k"], 1.0)
            self.assertEqual(len(listar_buffers(conn, int(v1_db["id"]))), 1)

            # Eliminar buffer en v2 no toca v1 (y si v2 no está en uso, mantiene v2)
            eliminar_buffer(conn, p_v2["buffers"][0]["id"])
            self.assertEqual(len(listar_buffers(conn, int(p_v2["id"]))), 0)
            self.assertEqual(len(listar_buffers(conn, int(v1_db["id"]))), 1)
            self.assertIsNotNone(b_v1["id"])

    def test_procedimientos_crud_y_desactivacion_sin_borrar(self) -> None:
        with get_connection(self.db_path) as conn:
            nuevo = crear_procedimiento(
                conn,
                nombre="Hydrafacial individual",
                categoria="Tratamientos faciales",
                mu=45.0,
                sigma=5.0,
                rho=10.0,
                requiere_maquina=False,
            )
            self.assertEqual(nuevo["nombre"], "Hydrafacial individual")
            self.assertTrue(nuevo["activo"])

            # Nombre duplicado (case-insensitive) rechazado
            with self.assertRaises(ValidationError):
                crear_procedimiento(
                    conn,
                    nombre="hydrafacial individual",
                    categoria="Tratamientos faciales",
                    mu=30.0,
                )

            # Desactivar conserva el registro en BD
            desact = cambiar_estado_procedimiento(conn, nuevo["id"], False)
            self.assertFalse(desact["activo"])
            activos = listar_procedimientos(conn, solo_activos=True)
            todos = listar_procedimientos(conn, solo_activos=False)
            self.assertEqual(len(todos), 10)
            self.assertEqual(len(activos), 9)

    def test_cabinas_crud(self) -> None:
        with get_connection(self.db_path) as conn:
            actualizada = actualizar_cabina(
                conn, 1, nombre="Cabina 1", colaboradora="Laura"
            )
            self.assertEqual(actualizada["colaboradora"], "Laura")

            # Cadena vacía vuelve a None
            limpia = actualizar_cabina(conn, 1, nombre="Cabina 1", colaboradora="   ")
            self.assertIsNone(limpia["colaboradora"])

            # Cabina fuera de 1..3 rechazada
            with self.assertRaises(ValidationError):
                actualizar_cabina(conn, 4, nombre="Cabina 4", colaboradora="Ana")

            cabinas = listar_cabinas(conn)
            self.assertEqual(len(cabinas), 3)


if __name__ == "__main__":
    unittest.main()
