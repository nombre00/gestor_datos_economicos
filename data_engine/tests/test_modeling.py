"""Pruebas de data_engine/modeling (procesos, curva_tasas y dinamica_deuda).
No usan la base de datos: trabajan con datos fabricados cuyos resultados se conocen de antemano.

Correr con:  python manage.py test data_engine.tests
"""
import unittest

import numpy as np
import pandas as pd

from data_engine.modeling import curva_tasas, dinamica_deuda, procesos, tasas_externas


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


if __name__ == "__main__":
    unittest.main()