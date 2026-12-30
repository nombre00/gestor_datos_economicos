"""Pruebas de data_engine/modeling (procesos, curva_tasas, dinamica_deuda, tasas_externas, cartera y motor_deuda) y del
transform del dataset 14 (colocaciones de Tesorería). No usan la base de datos: trabajan con datos fabricados cuyos resultados se conocen de antemano.

Correr con:  python manage.py test data_engine.tests
"""
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from data_engine.modeling import cartera, curva_tasas, dinamica_deuda, motor_deuda, procesos, tasas_externas
from data_engine.services.transform import colocacion_tesoreria


class ProcesosTest(unittest.TestCase):
    def test_simular_ar1_ejemplo_a_mano(self):
        # Ejemplo de la parte D1 del notebook 003: 2 meses × 3 caminos, calculado a mano.
        shocks = np.array([[0.5, -1.0, 0.0], [1.0, 0.2, -0.3]])
        resultado = procesos.simular_ar1(x0=2.61, a=0.062, b=0.969, sigma=0.197, shocks=shocks)
        esperado = np.array([[2.6896, 2.3941, 2.5911], [2.8652, 2.4213, 2.5137]])
        np.testing.assert_allclose(resultado.round(4), esperado)

    def test_simular_ar1_sin_sorpresas_vuelve_a_mu(self):
        # Sin sorpresas, después de una vida media debe quedar a medio camino entre x0 y mu.
        b, mu, x0 = 0.969, 2.0, 3.0
        camino = procesos.simular_ar1(x0, procesos.a_para_mu(mu, b), b, 0.2, np.zeros((240, 1)))
        meses = procesos.vida_media(b)
        self.assertAlmostEqual(camino[round(meses) - 1, 0], 2.5, delta=0.02)
        self.assertAlmostEqual(camino[-1, 0], mu, delta=0.01)

    def test_calcular_ar1_recupera_los_parametros(self):
        # Se fabrica una serie larga con parámetros conocidos y la estimación debe recuperarlos.
        rng = np.random.default_rng(1)
        a, b, sigma = 0.1, 0.95, 0.2
        x = procesos.simular_ar1(a / (1 - b), a, b, sigma, rng.standard_normal((20_000, 1)))[:, 0]
        serie = pd.Series(x)   # índice de enteros: 20.000 meses no caben en el rango de fechas de pandas
        parametros, residuos = procesos.calcular_ar1(serie)
        self.assertAlmostEqual(parametros["b"], b, delta=0.01)
        self.assertAlmostEqual(parametros["sigma"], sigma, delta=0.01)
        self.assertAlmostEqual(parametros["mu"], a / (1 - b), delta=0.15)
        self.assertEqual(len(residuos), len(serie) - 1)

    def test_calcular_ar1_tolera_huecos(self):
        # Con un mes vacío se pierden 2 pares (el del hueco y el siguiente), sin error.
        serie = pd.Series(np.linspace(1, 2, 50), index=pd.date_range("2000-01-01", periods=50, freq="MS"))
        serie.iloc[20] = np.nan
        parametros, _ = procesos.calcular_ar1(serie)
        self.assertEqual(parametros["pares_usados"], 47)

    def test_vida_media_y_ancla(self):
        self.assertAlmostEqual(procesos.vida_media(0.5), 1.0)
        self.assertTrue(np.isnan(procesos.vida_media(1.0)))
        self.assertAlmostEqual(procesos.a_para_mu(4.0, 0.969), 0.124)

    def test_shocks_correlacionados(self):
        rng = np.random.default_rng(7)
        base = [rng.standard_normal((200, 2000)) for _ in range(3)]
        objetivo = np.array([[1.0, 0.0, -0.45], [0.0, 1.0, 0.2], [-0.45, 0.2, 1.0]])
        mezcladas = procesos.shocks_correlacionados(objetivo, base)
        # Las dos primeras tienen correlación 0 entre sí: quedan idénticas a las originales.
        np.testing.assert_allclose(mezcladas[0], base[0])
        np.testing.assert_allclose(mezcladas[1], base[1])
        lograda = np.corrcoef(np.stack(mezcladas).reshape(3, -1))
        np.testing.assert_allclose(lograda, objetivo, atol=0.01)

    def test_matriz_definida_positiva_corrige(self):
        # Esta matriz no es definida positiva (correlaciones incompatibles entre sí).
        mala = np.array([[1.0, 0.9, -0.9], [0.9, 1.0, 0.9], [-0.9, 0.9, 1.0]])
        corregida = procesos.matriz_definida_positiva(mala)
        self.assertGreater(np.linalg.eigvalsh(corregida).min(), 0)
        np.testing.assert_allclose(np.diag(corregida), 1.0)

    def test_calcular_percentiles(self):
        fechas = pd.date_range("2026-10-01", periods=2, freq="MS")
        matriz = np.array([np.arange(101), np.arange(101) * 2], dtype=float)
        tabla = procesos.calcular_percentiles(matriz, fechas)
        self.assertEqual(list(tabla.columns), ["p5", "p25", "p50", "p75", "p95"])
        self.assertEqual(tabla.loc[fechas[0], "p50"], 50)
        self.assertEqual(tabla.loc[fechas[1], "p95"], 190)


class CurvaTasasTest(unittest.TestCase):
    def test_precio_bono(self):
        self.assertAlmostEqual(curva_tasas.precio_bono(6, 6, 10), 100.0)          # a la par
        self.assertLess(curva_tasas.precio_bono(3, 5, 10), 100)                   # tasa > cupón: bajo la par
        self.assertGreater(curva_tasas.precio_bono(5, 3, 10), 100)                # tasa < cupón: sobre la par
        self.assertAlmostEqual(curva_tasas.precio_bono(0, 4, 1), 100 / 1.02 ** 2)  # cupón cero

    def test_armar_curva(self):
        uno = np.ones((3, 2))
        spreads = {"UF 5 − 10": -0.3 * uno, "UF 20 − 10": 0.25 * uno, "UF 30 − 10": 0.35 * uno,
                   "pesos 5 − 10": -0.2 * uno}
        curva = curva_tasas.armar_curva(2.5 * uno, 5.7 * uno, 3.2 * uno, spreads)
        self.assertAlmostEqual(curva["UF 5"][0, 0], 2.2)
        self.assertAlmostEqual(curva["UF 30"][0, 0], 2.85)
        self.assertAlmostEqual(curva["pesos 5"][0, 0], 5.5)
        self.assertAlmostEqual(curva["pesos 20"][0, 0], 2.75 + 3.2)

    def test_calcular_spreads(self):
        fechas = pd.date_range("2020-01-01", periods=2, freq="MS")
        tasas = pd.DataFrame({
            curva_tasas.UF[5]: [1.0, 1.1], curva_tasas.UF[10]: [1.5, 1.5], curva_tasas.UF[20]: [1.8, 1.7],
            curva_tasas.UF[30]: [1.9, 1.8], curva_tasas.PESOS[5]: [4.0, 4.2], curva_tasas.PESOS[10]: [4.5, 4.4],
        }, index=fechas)
        spreads = curva_tasas.calcular_spreads(tasas)
        self.assertAlmostEqual(spreads.loc[fechas[0], "UF 5 − 10"], -0.5)
        self.assertAlmostEqual(spreads.loc[fechas[1], "pesos 5 − 10"], -0.2)


class DinamicaDeudaTest(unittest.TestCase):
    def _base_sin_ajuste(self):
        # Deuda que solo cambia por el déficit: D_t = D_(t-1) − balance_t. Así el ajuste debe ser 0.
        anios = range(2000, 2006)
        pib_real = pd.Series([100 * 1.03 ** k for k in range(6)], index=anios)
        pib_nominal = pib_real * pd.Series([1.04 ** k for k in range(6)], index=anios)
        deuda, intereses, balance = [40.0], [np.nan], [np.nan]
        for k in range(1, 6):
            interes = 0.05 * deuda[-1]
            bal = 1.0 - interes                      # superávit primario de 1, menos los intereses
            intereses.append(interes)
            balance.append(bal)
            deuda.append(deuda[-1] - bal)
        return pd.DataFrame({"deuda": deuda, "intereses": intereses, "balance": balance,
                             "pib_nominal": pib_nominal, "pib_real": pib_real}, index=anios)

    def test_descomponer_cierra_y_ajuste_cero(self):
        dinamica = dinamica_deuda.descomponer(self._base_sin_ajuste())
        suma = dinamica[dinamica_deuda.COMPONENTES].sum(axis=1) + dinamica["ajuste"]
        np.testing.assert_allclose(suma, dinamica["cambio_deuda"])
        np.testing.assert_allclose(dinamica["ajuste"], 0, atol=1e-10)
        np.testing.assert_allclose(dinamica["crecimiento_real_pct"], 3.0)

    def test_separar_ajuste_suma_el_ajuste(self):
        base = self._base_sin_ajuste()
        base.loc[2003, "deuda"] += 2   # algo que el balance no explica
        dinamica = dinamica_deuda.descomponer(base)
        financiamiento = pd.DataFrame({
            "pasivos_total": -base["balance"].fillna(0),
            "pasivos_deuda": -base["balance"].fillna(0),
            "bono_reconocimiento": 0.0,
        }, index=base.index)
        separado = dinamica_deuda.separar_ajuste(dinamica, base, financiamiento)
        np.testing.assert_allclose(separado[dinamica_deuda.AJUSTES].sum(axis=1), separado["ajuste"], atol=1e-10)


class TasasExternasTest(unittest.TestCase):
    def test_tasa_bono_nuevo_a_10_y_30_anios(self):
        self.assertAlmostEqual(float(tasas_externas.tasa_bono_nuevo(4.0, 100, 10)), 4.0 + 1.0 - 0.45)
        self.assertAlmostEqual(float(tasas_externas.tasa_bono_nuevo(4.0, 100, 30)), 4.0 + 1.0 - 0.45 + 0.038 * 20)

    def test_tasa_bono_nuevo_con_ruido(self):
        tasa = tasas_externas.tasa_bono_nuevo(np.full(3, 4.0), np.full(3, 100.0), 10, ruido=np.array([0.0, 1.0, -1.0]))
        np.testing.assert_allclose(tasa, [4.55, 4.86, 4.24])

    def test_tipo_cambio_sin_sorpresas_crece_a_la_tasa_de_depreciacion(self):
        caminos = tasas_externas.tipo_cambio_simulado(1000.0, 1.0, 3.0, np.zeros((12, 2)))
        np.testing.assert_allclose(caminos[-1], 1000.0 * np.exp(0.01))


class CarteraTest(unittest.TestCase):
    def test_parsear_nemotecnicos_locales(self):
        self.assertEqual(cartera.parsear_nemotecnico("BTP0600433"), (6.0, date(2033, 4, 1)))
        self.assertEqual(cartera.parsear_nemotecnico("BTU0300130"), (3.0, date(2030, 1, 1)))
        self.assertEqual(cartera.parsear_nemotecnico("BTP0000527"), (0.0, date(2027, 5, 1)))
        self.assertEqual(cartera.parsear_nemotecnico("BTP0231028"), (2.3, date(2028, 10, 1)))
        self.assertEqual(cartera.nemotecnico_local("btu", 3.0, date(2030, 1, 1)), "BTU0300130")

    def test_parsear_nemotecnicos_globales(self):
        self.assertEqual(cartera.parsear_nemotecnico("CHI 3 7/8 05/08/20"), (3.875, date(2020, 8, 5)))
        self.assertEqual(cartera.parsear_nemotecnico("CHI 0.1 26/01/27"), (0.1, date(2027, 1, 26)))
        self.assertEqual(cartera.parsear_nemotecnico("CHI 4 31/01/52"), (4.0, date(2052, 1, 31)))

    def test_nemotecnico_desconocido_falla(self):
        with self.assertRaises(ValueError):
            cartera.parsear_nemotecnico("LETRA 2025")

    def test_reapertura_se_suma_al_bono_original(self):
        dipres = cartera.cartera_dipres([
            {"nemotecnico": "BTP0600433", "moneda": "CLP", "anio": 2024, "stock_final": 100.0},
            {"nemotecnico": "BTP0600124", "moneda": "CLP", "anio": 2024, "stock_final": 0.0},
        ], 2024)
        nueva = cartera.colocaciones_locales([{
            "tipo_instrumento": "btp", "fecha_emision": date(2025, 3, 1), "fecha_vencimiento": date(2033, 4, 1),
            "monto_colocado": 0.00005, "monto_emitido": None, "tasa_caratula": 6.0,
        }], date(2025, 1, 1), date(2026, 12, 31))
        resultado = cartera.consolidar(dipres, nueva)
        self.assertEqual(len(resultado), 1)
        self.assertAlmostEqual(resultado.loc[0, "nominal"], 150.0)

    def test_en_pesos_convierte_e_intereses(self):
        c = pd.DataFrame([{"nemotecnico": "X", "moneda": "usd", "vencimiento": date(2030, 1, 1),
                           "cupon": 5.0, "nominal": 1000.0}])
        r = cartera.en_pesos(c, {"usd": 900.0})
        self.assertAlmostEqual(r.loc[0, "nominal_clp"], 900_000.0)
        self.assertAlmostEqual(r.loc[0, "intereses_anuales_clp"], 45_000.0)

    def test_tasa_cupon_cero_en_pesos(self):
        movimientos = [{"nemotecnico": "BTP0000527", "moneda": "clp", "fecha": date(2022, 5, 1),
                        "tipo_movimiento": "emision_caja", "monto_nominal": 100.0, "monto_liquidacion": 100 / 1.05 ** 5}]
        tasas = cartera.tasa_cupon_cero(movimientos)
        self.assertAlmostEqual(tasas["BTP0000527"], 5.0, places=1)

    def test_cupon_cero_sin_tasa_falla(self):
        c = pd.DataFrame([{"nemotecnico": "BTP0000527", "moneda": "clp", "vencimiento": date(2027, 5, 1),
                           "cupon": 0.0, "nominal": 100.0}])
        with self.assertRaises(ValueError):
            cartera.con_tasa_costo(c, {})

    def test_cupon_cero_con_tasa_de_respaldo(self):
        c = pd.DataFrame([{"nemotecnico": "BTP0000527", "moneda": "clp", "vencimiento": date(2027, 5, 1),
                           "cupon": 0.0, "nominal": 100.0}])
        r = cartera.con_tasa_costo(c, {}, tasa_respaldo={"clp": 5.5})
        self.assertAlmostEqual(r.loc[0, "tasa_costo"], 5.5)

    def test_reapertura_de_hacienda_se_suma_al_bono_dipres(self):
        # Una reapertura del dataset 14 (vencimiento 01-abr-56) cae en el mismo bono que la DIPRES (día 1 del mes).
        base = cartera.cartera_dipres(
            [{"nemotecnico": "BTP0610456", "moneda": "CLP", "anio": 2024, "stock_final": 1e12}], 2024)
        colocadas = cartera.colocaciones_tesoreria([
            {"fecha_colocacion": date(2025, 1, 30), "nemotecnico": "BTP0610456", "tipo": "btp", "moneda": "clp",
             "cupon": Decimal("6.1"), "vencimiento": date(2056, 4, 1), "monto": Decimal("33000000000")},
            {"fecha_colocacion": date(2025, 2, 4), "nemotecnico": "BTP0001025", "tipo": "letra", "moneda": "clp",
             "cupon": Decimal("0"), "vencimiento": date(2025, 10, 24), "monto": Decimal("4e11")},
            {"fecha_colocacion": date(2027, 1, 5), "nemotecnico": "BTP0610456", "tipo": "btp", "moneda": "clp",
             "cupon": Decimal("6.1"), "vencimiento": date(2056, 4, 1), "monto": Decimal("1e10")},
        ], date(2025, 1, 1), date(2026, 12, 31), incluir_letras=False)
        total = cartera.consolidar(base, colocadas)
        self.assertEqual(len(total), 1)
        self.assertEqual(total.loc[0, "nominal"], 1.033e12)


class ColocacionTesoreriaTransformTest(unittest.TestCase):
    # Dos filas con los dos formatos de comillas de Hacienda (2025 y 2026), "sept", un global y la corrección.
    CSV = (
        '"Resumen colocaciones 2025"\n\n"Fecha Colocación";Bono;Nemo;ISIN;Vencimiento;"Colocado (Moneda Original)"\n'
        '"\n15-abr-25";"BTP-2029 (R)";BTP0581029;CL0002951094;01-oct-29;80.000.000\n'
        '"\n24-jun-25";"EUR 3,80 2035";N.A.;XS3107229281;01-jul-35;1.300.000.000\n'
        '27-ene-26";"Letra Septiembre 2026 Pesos";BTP0000926;CL0003068666;29-sept-26;"350.000.000.000\n'
        '27-ene-26";"BTU-2028 (R)";BTU0001028;CL0002668839;01-oct-28;"800.000   \n'
    )

    def test_leer_archivo(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "Resumen colocaciones 2025.csv"
            ruta.write_text(self.CSV, encoding="utf-8")
            filas = colocacion_tesoreria.transformar([ruta])
        self.assertEqual(len(filas), 4)
        btp, eur, letra, btu = filas
        self.assertEqual(btp["monto"], Decimal("80000000000"))        # corrección de los tres ceros
        self.assertTrue(btp["es_reapertura"])
        self.assertEqual((eur["nemotecnico"], eur["moneda"], eur["cupon"]), ("CHI 3.8 01/07/35", "eur", Decimal("3.80")))
        self.assertEqual((letra["tipo"], letra["vencimiento"]), ("letra", date(2026, 9, 29)))
        self.assertEqual((btu["moneda"], btu["monto"], btu["cupon"]), ("uf", Decimal("800000"), Decimal("0")))


class MotorDeudaTest(unittest.TestCase):
    @staticmethod
    def _cartera(filas):
        return pd.DataFrame(filas, columns=["nemotecnico", "moneda", "vencimiento", "nominal", "tasa_costo"])

    def test_ejemplo_a_mano(self):
        # Un bono en pesos de 100 al 5% que vence en 2028; sin déficit primario; se refinancia todo a 2 años al 6%.
        # 2027: intereses 5, se emiten 5 (vencen 2029). 2028: intereses 5 + 0,3; vencen 100; se emiten 105,3.
        # 2029: intereses 0,3 + 6,318; vencen los 5 de 2027; se emiten 11,618.
        c = self._cartera([("BTP", "clp", date(2028, 3, 1), 100.0, 5.0)])
        r = motor_deuda.simular(c, range(2027, 2030), np.full((3, 1), 1000.0), {}, {"BTP 2": 6.0}, 0.0,
                                estrategia=(("BTP 2", "clp", 2, 1.0),))
        np.testing.assert_allclose(r["intereses"][:, 0], [5.0, 5.3, 6.618])
        np.testing.assert_allclose(r["amortizaciones"][:, 0], [0.0, 100.0, 5.0])
        np.testing.assert_allclose(r["emision"][:, 0], [5.0, 105.3, 11.618])
        np.testing.assert_allclose(r["deuda"][:, 0], [105.0, 110.3, 116.918])

    def test_identidad_deuda_igual_deficit_mas_intereses(self):
        # Con tipos de cambio constantes, la deuda sube exactamente déficit primario + intereses − uso de activos.
        c = self._cartera([("A", "clp", date(2028, 1, 1), 300.0, 4.0), ("B", "uf", date(2031, 1, 1), 10.0, 2.0)])
        rng = np.random.default_rng(3)
        pib = 1000 * (1 + rng.random((6, 4)))
        r = motor_deuda.simular(
            c, range(2027, 2033), pib, {"uf": 40.0}, {"BTP 5": 6 * np.ones((6, 4)), "BTU 3": 3.0}, 1.5,
            estrategia=(("BTP 5", "clp", 5, 0.6), ("BTU 3", "uf", 3, 0.4)), uso_activos=np.arange(6.0))
        deuda_previa = np.vstack([np.full(4, 300.0 + 10.0 * 40), r["deuda"][:-1]])
        cambio = r["deuda"] - deuda_previa
        np.testing.assert_allclose(cambio, r["deficit_primario"] + r["intereses"] - np.arange(6.0)[:, None])

    def test_valorizacion_por_tipo_de_cambio(self):
        # Un bono en dólares a tasa 0 y sin déficit: la deuda en pesos solo sigue al dólar.
        c = self._cartera([("CHI", "usd", date(2040, 1, 1), 10.0, 0.0)])
        r = motor_deuda.simular(c, [2027, 2028], np.full((2, 1), 1000.0), {"usd": np.array([2.0, 4.0])},
                                {"BTP 10": 5.0}, 0.0, estrategia=(("BTP 10", "clp", 10, 1.0),))
        np.testing.assert_allclose(r["deuda"][:, 0], [20.0, 40.0])
        np.testing.assert_allclose(r["deuda_pib"][:, 0], [2.0, 4.0])

    def test_falta_tipo_de_cambio_falla(self):
        c = self._cartera([("CHI", "eur", date(2040, 1, 1), 10.0, 1.0)])
        with self.assertRaises(ValueError):
            motor_deuda.simular(c, [2027], np.full((1, 1), 1000.0), {}, {"BTP 10": 5.0}, 0.0,
                                estrategia=(("BTP 10", "clp", 10, 1.0),))

    def test_a_anual_y_costo_en_riesgo(self):
        fechas = pd.date_range("2027-01-01", periods=24, freq="MS")
        matriz = np.arange(24.0)[:, None] * np.ones((1, 3))
        np.testing.assert_allclose(motor_deuda.a_anual(matriz, fechas, [2027, 2028])[:, 0], [5.5, 17.5])
        np.testing.assert_allclose(motor_deuda.a_anual(matriz, fechas, [2027, 2028], "cierre")[:, 0], [11, 23])
        with self.assertRaises(ValueError):
            motor_deuda.a_anual(matriz, fechas, [2029])
        tabla = motor_deuda.costo_en_riesgo(np.arange(101.0)[None, :], [2027])
        self.assertAlmostEqual(tabla.loc[2027, "costo_en_riesgo"], 45.0)


if __name__ == "__main__":
    unittest.main()