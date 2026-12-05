"""Pruebas unitarias obligatorias del motor de planeación (SPEC.md sección 11.1, casos 1–9).

IMPORTANTE: Todos los valores numéricos de este archivo son FIXTURES SOLO DE PRUEBA
y no representan parámetros del negocio.
"""

from __future__ import annotations

import ast
from pathlib import Path
import unittest

from engine.blocks import calcular_bloque
from engine.calendars import (
    calcular_huecos_cabina,
    maquina_libre_en,
    validar_agenda_completa,
    validar_cita_factible,
)
from engine.models import (
    BloqueBuffer,
    CitaPlaneada,
    MotorError,
    ParametrosPlaneacion,
    ProcedimientoSpec,
)
from engine.planner import planear_solicitud, sugerir_proximos_dias


# Fixtures claramente marcados como SOLO DE PRUEBA
FIXTURE_PROC_LASER = ProcedimientoSpec(
    id=1,
    nombre="[TEST] Láser Mediano",
    mu=20.0,
    sigma=3.0,
    rho=5.0,
    requiere_maquina=True,
)
FIXTURE_PROC_FACIAL = ProcedimientoSpec(
    id=2,
    nombre="[TEST] Facial Sin Máquina",
    mu=40.0,
    sigma=4.0,
    rho=10.0,
    requiere_maquina=False,
)
FIXTURE_PROC_CORTO = ProcedimientoSpec(
    id=3,
    nombre="[TEST] Servicio Corto 30 min",
    mu=25.0,
    sigma=0.0,
    rho=5.0,
    requiere_maquina=False,
)
FIXTURE_PROC_LASER_30 = ProcedimientoSpec(
    id=4,
    nombre="[TEST] Láser 30 min exactos",
    mu=20.0,
    sigma=0.0,
    rho=5.0,
    requiere_maquina=True,
)


class TestPhase2Planner(unittest.TestCase):
    # ------------------------------------------------------------------
    # Caso obligatorio 1: Cálculo de Δ con y sin máquina (m·δ = 0 si m = 0)
    # ------------------------------------------------------------------
    def test_01_calculo_delta_con_y_sin_maquina_y_ceil(self) -> None:
        # Con máquina: 5 + 20 + 1.5 * 3 + 6 = 35.5 -> ceil = 36
        res_laser = calcular_bloque(FIXTURE_PROC_LASER, k=1.5, delta=6.0)
        self.assertAlmostEqual(res_laser.delta_exacto, 35.5, places=6)
        self.assertEqual(res_laser.termino_maquina, 6.0)
        self.assertEqual(res_laser.delta_reservado, 36)

        # Sin máquina: m·δ se anula incluso si delta=10 o delta=None
        res_sin_1 = calcular_bloque(FIXTURE_PROC_FACIAL, k=1.0, delta=10.0)
        res_sin_2 = calcular_bloque(FIXTURE_PROC_FACIAL, k=1.0, delta=None)
        self.assertEqual(res_sin_1.termino_maquina, 0.0)
        self.assertAlmostEqual(res_sin_1.delta_exacto, 54.0, places=6)
        self.assertEqual(res_sin_1.delta_reservado, 54)
        self.assertEqual(res_sin_2.delta_reservado, 54)

        # Con máquina y delta=None debe fallar
        with self.assertRaises(MotorError):
            calcular_bloque(FIXTURE_PROC_LASER, k=1.0, delta=None)

    # ------------------------------------------------------------------
    # Caso obligatorio 2: Sin solapamiento en cabina, sin solapamiento con
    # buffer y siempre dentro de [0, T]
    # ------------------------------------------------------------------
    def test_02_sin_solapamiento_cabina_buffer_ni_fuera_de_jornada(self) -> None:
        params = ParametrosPlaneacion(
            duracion_jornada_T=240,
            k=1.0,
            delta=5.0,
            grilla_g=5,
            buffers=(BloqueBuffer(inicio=90, fin=120, etiqueta="[TEST] Pausa"),),
        )
        citas: list[CitaPlaneada] = []

        # Agendar secuencialmente 15 citas cortas (30 min cada una)
        for idx in range(1, 16):
            res = planear_solicitud(FIXTURE_PROC_CORTO, params, citas)
            self.assertTrue(res.disponible, f"Debería caber la cita #{idx}")
            rec = res.recomendada
            assert rec is not None
            # Validar explícitamente restricciones 1–5 antes de agregar
            fact = validar_cita_factible(
                s_n=rec.s_n,
                c_n=rec.c_n,
                delta_reservado=rec.delta_reservado,
                requiere_maquina=False,
                citas_existentes=citas,
                buffers=params.buffers,
                duracion_jornada_T=params.duracion_jornada_T,
            )
            self.assertTrue(fact.factible, f"Violaciones: {fact.violaciones}")
            self.assertGreaterEqual(rec.s_n, 0)
            self.assertLessEqual(rec.fin_reservado, params.duracion_jornada_T)
            citas.append(
                CitaPlaneada(
                    id=f"c{idx}",
                    procedimiento_id=FIXTURE_PROC_CORTO.id,
                    s_n=rec.s_n,
                    c_n=rec.c_n,
                    delta_reservado=rec.delta_reservado,
                    requiere_maquina=False,
                )
            )

        agenda_ok = validar_agenda_completa(
            citas, params.buffers, params.duracion_jornada_T
        )
        self.assertTrue(agenda_ok.factible, f"Violaciones: {agenda_ok.violaciones}")

    # ------------------------------------------------------------------
    # Caso obligatorio 3: Dos citas con máquina nunca se solapan en tiempo,
    # aunque estén en cabinas distintas (incluyendo margen δ)
    # ------------------------------------------------------------------
    def test_03_exclusividad_maquina_entre_cabinas_con_margen_delta(self) -> None:
        # Láser: rho(5) + mu(20) + k*sigma(0) + delta(5) = 30 min (incluye margen δ = 5)
        params = ParametrosPlaneacion(
            duracion_jornada_T=150,
            k=1.0,
            delta=5.0,
            grilla_g=5,
        )
        # Pre-ocupar parcialmente cabinas 1, 2 y 3 con servicios SIN máquina para que las 3 cabinas
        # reciban citas láser en distintos momentos, comprobando exclusividad de la máquina entre cabinas.
        citas: list[CitaPlaneada] = [
            CitaPlaneada("no_laser_c1", 2, s_n=30, c_n=1, delta_reservado=120, requiere_maquina=False),
            CitaPlaneada("no_laser_c2", 2, s_n=60, c_n=2, delta_reservado=90, requiere_maquina=False),
            CitaPlaneada("no_laser_c3", 2, s_n=90, c_n=3, delta_reservado=60, requiere_maquina=False),
        ]

        citas_laser: list[CitaPlaneada] = []
        for idx in range(1, 4):
            res = planear_solicitud(FIXTURE_PROC_LASER_30, params, citas)
            self.assertTrue(res.disponible, f"Láser #{idx} debería caber")
            rec = res.recomendada
            assert rec is not None
            nueva = CitaPlaneada(
                id=f"L{idx}",
                procedimiento_id=FIXTURE_PROC_LASER_30.id,
                s_n=rec.s_n,
                c_n=rec.c_n,
                delta_reservado=rec.delta_reservado,
                requiere_maquina=True,
            )
            citas.append(nueva)
            citas_laser.append(nueva)

        # Verificar que las 3 citas láser se ubicaron en las 3 cabinas distintas y NO se solapan en tiempo
        self.assertEqual({c.c_n for c in citas_laser}, {1, 2, 3})
        ordenadas = sorted(citas_laser, key=lambda c: c.s_n)
        for anterior, siguiente in zip(ordenadas, ordenadas[1:]):
            self.assertLessEqual(
                anterior.fin_reservado,
                siguiente.s_n,
                f"Solapamiento láser entre {anterior} y {siguiente}",
            )
        # Además, validar que las 3 citas ocupan [0,30), [30,60), [60,90) respetando δ = 5 en cada bloque
        self.assertEqual([(c.s_n, c.fin_reservado) for c in ordenadas], [(0, 30), (30, 60), (60, 90)])

    # ------------------------------------------------------------------
    # Caso obligatorio 4: Cita con máquina rechazada en hueco libre si la
    # máquina está ocupada, y aceptada cuando se libera
    # ------------------------------------------------------------------
    def test_04_maquina_ocupada_rechaza_hueco_y_acepta_al_liberarse(self) -> None:
        params = ParametrosPlaneacion(
            duracion_jornada_T=120,
            k=1.0,
            delta=5.0,
            grilla_g=5,
        )
        # Cabina 1 ocupa la máquina en [0, 60). Cabinas 2 y 3 están totalmente libres en [0, 60),
        # pero ninguna puede tomar láser antes de t = 60.
        citas_existentes = [
            CitaPlaneada(
                id="L_cab1",
                procedimiento_id=FIXTURE_PROC_LASER_30.id,
                s_n=0,
                c_n=1,
                delta_reservado=60,
                requiere_maquina=True,
            )
        ]

        # Ventana [0, 60): cabinas 2 y 3 están libres pero la máquina está ocupada -> sin cupo
        res_bloqueado = planear_solicitud(
            FIXTURE_PROC_LASER_30,
            params,
            citas_existentes,
            ventana_inicio=0,
            ventana_fin=60,
        )
        self.assertFalse(res_bloqueado.disponible)
        self.assertIsNone(res_bloqueado.recomendada)

        # Sin restricción de ventana: se acepta justo cuando se libera la máquina en t = 60
        res_libre = planear_solicitud(
            FIXTURE_PROC_LASER_30,
            params,
            citas_existentes,
        )
        self.assertTrue(res_libre.disponible)
        assert res_libre.recomendada is not None
        self.assertEqual(res_libre.recomendada.s_n, 60)
        # Además en Cabina 1 el hueco es [60, 120) (60 min -> sobrante 30), menor que [0, 120) en C2/C3 (sobrante 90)
        self.assertEqual(res_libre.recomendada.c_n, 1)
        self.assertTrue(maquina_libre_en(citas_existentes, 60, 90))

    # ------------------------------------------------------------------
    # Caso obligatorio 5: Best-Fit elige el hueco de menor sobrante
    # ------------------------------------------------------------------
    def test_05_best_fit_elige_menor_sobrante(self) -> None:
        # Servicio corto de Δ = 30 min. Jornada T = 180.
        params = ParametrosPlaneacion(
            duracion_jornada_T=180,
            k=1.0,
            delta=5.0,
            grilla_g=5,
        )
        # Cabina 1: citas en [0, 60) y [95, 180) -> único hueco [60, 95) de 35 min (sobrante = 5 min)
        # Cabina 2: cita en [0, 120) -> hueco [120, 180) de 60 min (sobrante = 30 min)
        # Cabina 3: libre [0, 180) -> hueco de 180 min (sobrante = 150 min)
        # Aunque Cabina 3 está menos cargada, Best-Fit debe elegir Cabina 1 (menor sobrante = 5).
        citas_existentes = [
            CitaPlaneada("c1a", 3, s_n=0, c_n=1, delta_reservado=60, requiere_maquina=False),
            CitaPlaneada("c1b", 3, s_n=95, c_n=1, delta_reservado=85, requiere_maquina=False),
            CitaPlaneada("c2a", 3, s_n=0, c_n=2, delta_reservado=120, requiere_maquina=False),
        ]

        res = planear_solicitud(FIXTURE_PROC_CORTO, params, citas_existentes)
        self.assertTrue(res.disponible)
        assert res.recomendada is not None
        self.assertEqual(res.recomendada.c_n, 1)
        self.assertEqual(res.recomendada.s_n, 60)
        self.assertEqual(res.recomendada.sobrante, 5)
        self.assertEqual(res.registro_decision.regla_decisoria, "Best-Fit")

    # ------------------------------------------------------------------
    # Caso obligatorio 6: Least-Loaded desempata sobrantes iguales
    # ------------------------------------------------------------------
    def test_06_least_loaded_desempata_sobrantes_iguales(self) -> None:
        # Servicio corto Δ = 30 min. Jornada T = 180, buffer en [60, 120).
        # Así todas las cabinas tienen un hueco de 60 min en la mañana [0, 60) y 60 min en la tarde [120, 180).
        params = ParametrosPlaneacion(
            duracion_jornada_T=180,
            k=1.0,
            delta=5.0,
            grilla_g=5,
            buffers=(BloqueBuffer(60, 120, "[TEST] Almuerzo"),),
        )
        # Cabina 1 tiene ocupada toda la mañana [0, 60) -> carga = 60, hueco libre [120, 180) (60 min)
        # Cabina 2 tiene ocupada toda la mañana [0, 60) -> carga = 60, hueco libre [120, 180) (60 min)
        # Cabina 3 está libre -> carga = 0, huecos libres [0, 60) y [120, 180) (ambos de 60 min, sobrante = 30)
        # Todas las opciones empatan en Best-Fit (sobrante = 30 min), pero Least-Loaded debe elegir Cabina 3.
        citas_existentes = [
            CitaPlaneada("c1", 3, s_n=0, c_n=1, delta_reservado=60, requiere_maquina=False),
            CitaPlaneada("c2", 3, s_n=0, c_n=2, delta_reservado=60, requiere_maquina=False),
        ]

        res = planear_solicitud(FIXTURE_PROC_CORTO, params, citas_existentes)
        self.assertTrue(res.disponible)
        assert res.recomendada is not None
        self.assertEqual(res.recomendada.c_n, 3)
        self.assertEqual(res.recomendada.s_n, 0)
        self.assertEqual(res.recomendada.carga_cabina, 0)
        self.assertEqual(res.recomendada.sobrante, 30)
        self.assertEqual(res.registro_decision.regla_decisoria, "Least-Loaded")

    # ------------------------------------------------------------------
    # Caso obligatorio 7: Desempates deterministas (misma entrada -> misma salida)
    # ------------------------------------------------------------------
    def test_07_desempates_deterministas(self) -> None:
        params = ParametrosPlaneacion(
            duracion_jornada_T=180,
            k=1.0,
            delta=5.0,
            grilla_g=10,
        )
        # Con agenda vacía: las 3 cabinas empatan en sobrante (150) y carga (0).
        # Desempate 1: inicio más temprano (s = 0). Desempate 2: menor cabina (c = 1).
        resultados = [
            planear_solicitud(FIXTURE_PROC_CORTO, params, ()) for _ in range(10)
        ]
        primero = resultados[0]
        self.assertTrue(primero.disponible)
        assert primero.recomendada is not None
        self.assertEqual(primero.recomendada.s_n, 0)
        self.assertEqual(primero.recomendada.c_n, 1)
        self.assertEqual(
            primero.registro_decision.regla_decisoria,
            "Desempate: menor número de cabina",
        )
        for r in resultados[1:]:
            self.assertEqual(r, primero)

    # ------------------------------------------------------------------
    # Caso obligatorio 8: Una cita confirmada no cambia al llegar nuevas solicitudes
    # ------------------------------------------------------------------
    def test_08_citas_confirmadas_inmutables_ante_nuevas_solicitudes(self) -> None:
        params = ParametrosPlaneacion(
            duracion_jornada_T=240,
            k=1.0,
            delta=5.0,
            grilla_g=5,
        )
        cita_inicial = CitaPlaneada(
            id="fija_1",
            procedimiento_id=FIXTURE_PROC_FACIAL.id,
            s_n=30,
            c_n=2,
            delta_reservado=54,
            requiere_maquina=False,
        )
        citas = [cita_inicial]
        instantanea_antes = list(citas)

        for _ in range(5):
            res = planear_solicitud(FIXTURE_PROC_CORTO, params, citas)
            self.assertTrue(res.disponible)
            # La lista pasada no fue mutada por el planeador
            self.assertEqual(citas[:1], instantanea_antes)
            assert res.recomendada is not None
            # La nueva recomendación nunca sobreescribe ni solapa a cita_inicial
            if res.recomendada.c_n == cita_inicial.c_n:
                self.assertFalse(
                    cita_inicial.intervalo.se_solapa_con(
                        CitaPlaneada(
                            "tmp", 3, res.recomendada.s_n, res.recomendada.c_n, 30, False
                        ).intervalo
                    )
                )

    # ------------------------------------------------------------------
    # Caso obligatorio 9: Sin disponibilidad devuelve vacío y sugiere días posteriores
    # ------------------------------------------------------------------
    def test_09_sin_disponibilidad_devuelve_vacio_y_sugiere_dias_posteriores(self) -> None:
        params = ParametrosPlaneacion(
            duracion_jornada_T=60,
            k=1.0,
            delta=5.0,
            grilla_g=5,
        )
        # Día 0 lleno en las 3 cabinas
        dia_lleno = [
            CitaPlaneada("a1", 3, s_n=0, c_n=1, delta_reservado=60, requiere_maquina=False),
            CitaPlaneada("a2", 3, s_n=0, c_n=2, delta_reservado=60, requiere_maquina=False),
            CitaPlaneada("a3", 3, s_n=0, c_n=3, delta_reservado=60, requiere_maquina=False),
        ]
        res_hoy = planear_solicitud(FIXTURE_PROC_CORTO, params, dia_lleno)
        self.assertFalse(res_hoy.disponible)
        self.assertIsNone(res_hoy.recomendada)
        self.assertEqual(res_hoy.alternativas, ())
        self.assertEqual(res_hoy.todas_factibles, ())

        # Días posteriores: día +1 también lleno, día +2 parcial, día +3 vacío
        proximos = [
            ("2026-12-05", dia_lleno),
            (
                "2026-12-06",
                [
                    CitaPlaneada("b1", 3, s_n=0, c_n=1, delta_reservado=60, requiere_maquina=False),
                    CitaPlaneada("b2", 3, s_n=0, c_n=2, delta_reservado=30, requiere_maquina=False),
                ],
            ),
            ("2026-12-07", []),
        ]
        sugerencias = sugerir_proximos_dias(
            FIXTURE_PROC_CORTO,
            params,
            proximos,
            max_sugerencias=3,
        )
        self.assertEqual([s.etiqueta_dia for s in sugerencias], ["2026-12-06", "2026-12-07"])
        # En 2026-12-06, Cabina 2 tiene hueco exacto [30, 60) -> sobrante 0 (Best-Fit)
        self.assertEqual(sugerencias[0].recomendada.c_n, 2)
        self.assertEqual(sugerencias[0].recomendada.s_n, 30)
        self.assertEqual(sugerencias[0].recomendada.sobrante, 0)

    # ------------------------------------------------------------------
    # Pruebas complementarias de robustez
    # ------------------------------------------------------------------
    def test_alternativas_tienen_horas_inicio_distintas(self) -> None:
        params = ParametrosPlaneacion(
            duracion_jornada_T=120,
            k=1.0,
            delta=5.0,
            grilla_g=10,
        )
        res = planear_solicitud(
            FIXTURE_PROC_CORTO, params, (), num_alternativas=3
        )
        self.assertTrue(res.disponible)
        assert res.recomendada is not None
        inicios = [res.recomendada.s_n] + [a.s_n for a in res.alternativas]
        self.assertEqual(len(inicios), len(set(inicios)))
        self.assertEqual(len(res.alternativas), 3)

    def test_ventana_preferida_filtra_inicios_pero_sobrante_es_del_hueco_real(self) -> None:
        params = ParametrosPlaneacion(
            duracion_jornada_T=180,
            k=1.0,
            delta=5.0,
            grilla_g=10,
        )
        # Cabina 1 tiene hueco físico [0, 180) (sobrante = 150)
        # Cabina 2 tiene hueco físico [60, 120) de 60 min (sobrante = 30)
        citas = [
            CitaPlaneada("c2a", 3, s_n=0, c_n=2, delta_reservado=60, requiere_maquina=False),
            CitaPlaneada("c2b", 3, s_n=120, c_n=2, delta_reservado=60, requiere_maquina=False),
        ]
        res = planear_solicitud(
            FIXTURE_PROC_CORTO,
            params,
            citas,
            ventana_inicio=60,
            ventana_fin=120,
        )
        self.assertTrue(res.disponible)
        assert res.recomendada is not None
        self.assertEqual(res.recomendada.c_n, 2)
        self.assertEqual(res.recomendada.sobrante, 30)
        # Confirmar que cualquier candidata de Cabina 1 conserva sobrante=150 (del hueco real [0,180))
        cands_c1 = [f for f in res.todas_factibles if f.c_n == 1]
        self.assertTrue(cands_c1)
        self.assertTrue(all(f.sobrante == 150 for f in cands_c1))

    def test_validacion_manual_reporta_restricciones_1_a_5(self) -> None:
        buffers = (BloqueBuffer(60, 90, "Almuerzo"),)
        existentes = [
            CitaPlaneada("c1", 1, s_n=0, c_n=1, delta_reservado=30, requiere_maquina=True)
        ]

        # Restricción 1 (solapamiento en cabina)
        r1 = validar_cita_factible(
            s_n=15, c_n=1, delta_reservado=30, requiere_maquina=False,
            citas_existentes=existentes, buffers=buffers, duracion_jornada_T=180,
        )
        self.assertFalse(r1.factible)
        self.assertTrue(any("Restricción 1" in v for v in r1.violaciones))

        # Restricción 2 (máquina ocupada en otra cabina)
        r2 = validar_cita_factible(
            s_n=10, c_n=2, delta_reservado=30, requiere_maquina=True,
            citas_existentes=existentes, buffers=buffers, duracion_jornada_T=180,
        )
        self.assertFalse(r2.factible)
        self.assertTrue(any("Restricción 2" in v for v in r2.violaciones))

        # Restricción 3 (solapamiento con buffer)
        r3 = validar_cita_factible(
            s_n=50, c_n=2, delta_reservado=20, requiere_maquina=False,
            citas_existentes=existentes, buffers=buffers, duracion_jornada_T=180,
        )
        self.assertFalse(r3.factible)
        self.assertTrue(any("Restricción 3" in v for v in r3.violaciones))

        # Restricción 4 (s_n < 0)
        r4 = validar_cita_factible(
            s_n=-5, c_n=2, delta_reservado=20, requiere_maquina=False,
            citas_existentes=existentes, buffers=buffers, duracion_jornada_T=180,
        )
        self.assertFalse(r4.factible)
        self.assertTrue(any("Restricción 4" in v for v in r4.violaciones))

        # Restricción 5 (s_n + delta > T)
        r5 = validar_cita_factible(
            s_n=170, c_n=2, delta_reservado=20, requiere_maquina=False,
            citas_existentes=existentes, buffers=buffers, duracion_jornada_T=180,
        )
        self.assertFalse(r5.factible)
        self.assertTrue(any("Restricción 5" in v for v in r5.violaciones))

    def test_huecos_con_multiples_citas_y_buffers(self) -> None:
        buffers = (BloqueBuffer(60, 80, "B1"),)
        citas = [
            CitaPlaneada("c1", 3, s_n=10, c_n=1, delta_reservado=20, requiere_maquina=False),
            CitaPlaneada("c2", 3, s_n=100, c_n=1, delta_reservado=30, requiere_maquina=False),
        ]
        huecos = calcular_huecos_cabina(citas, buffers, 150, cabina_id=1)
        self.assertEqual(
            [(h.inicio, h.fin) for h in huecos],
            [(0, 10), (30, 60), (80, 100), (130, 150)],
        )

    def test_aislamiento_puro_del_paquete_engine(self) -> None:
        """Verifica por AST que engine/ no importa BD, Streamlit, red ni reloj."""
        prohibidos = {"sqlite3", "streamlit", "db", "ui", "datetime", "time", "requests", "urllib"}
        engine_dir = Path(__file__).resolve().parent.parent
        for py_file in engine_dir.glob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        raiz = alias.name.split(".")[0]
                        self.assertNotIn(
                            raiz, prohibidos, f"{py_file.name} importa módulo prohibido: {raiz}"
                        )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    raiz = node.module.split(".")[0]
                    self.assertNotIn(
                        raiz, prohibidos, f"{py_file.name} importa módulo prohibido: {raiz}"
                    )



    def test_desempate_inicio_mas_temprano_entre_huecos_iguales(self) -> None:
        params = ParametrosPlaneacion(
            duracion_jornada_T=180,
            k=1.0,
            delta=5.0,
            grilla_g=10,
            buffers=(BloqueBuffer(60, 120, "[TEST] Almuerzo"),),
        )
        # Cabinas 2 y 3 llenas; Cabina 1 tiene dos huecos idénticos [0, 60) y [120, 180)
        citas = [
            CitaPlaneada("c2a", 3, s_n=0, c_n=2, delta_reservado=60, requiere_maquina=False),
            CitaPlaneada("c2b", 3, s_n=120, c_n=2, delta_reservado=60, requiere_maquina=False),
            CitaPlaneada("c3a", 3, s_n=0, c_n=3, delta_reservado=60, requiere_maquina=False),
            CitaPlaneada("c3b", 3, s_n=120, c_n=3, delta_reservado=60, requiere_maquina=False),
        ]
        res = planear_solicitud(FIXTURE_PROC_CORTO, params, citas)
        self.assertTrue(res.disponible)
        assert res.recomendada is not None
        self.assertEqual(res.recomendada.c_n, 1)
        self.assertEqual(res.recomendada.s_n, 0)
        self.assertEqual(
            res.registro_decision.regla_decisoria,
            "Desempate: inicio más temprano",
        )


if __name__ == "__main__":
    unittest.main()
