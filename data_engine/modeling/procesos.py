"""Procesos estocásticos para simular variables macro y financieras.

- AR(1): x_t = a + b · x_(t-1) + sigma · e_t, con e_t normal estándar.
- Simulación Monte Carlo de muchos caminos a la vez (filas = meses, columnas = caminos).
- Sorpresas correlacionadas con la descomposición de Cholesky.
- Resumen de los caminos en percentiles por fecha.
Origen: notebook 003_modelo_tasas (partes B, D y E). No depende de Django.
"""
import numpy as np
import pandas as pd

PERCENTILES = (0.05, 0.25, 0.5, 0.75, 0.95)


def vida_media(b):
    """Períodos que tarda un shock en reducirse a la mitad. nan si b no está entre 0 y 1."""
    return np.log(0.5) / np.log(b) if 0 < b < 1 else np.nan


def a_para_mu(mu, b):
    """Intercepto a que hace que el AR(1) vuelva a `mu`, manteniendo b: a = mu · (1 − b).
    Se usa para los escenarios de ancla (misma dinámica, distinto nivel de largo plazo)."""
    return mu * (1 - b)


def calcular_ar1(serie):
    """Estima un AR(1) por mínimos cuadrados con los pares (mes anterior, mes actual) que tienen ambos datos.
    Tolera huecos: los pares incompletos se descartan. La serie debe tener frecuencia regular (ej. asfreq("MS"))
    para que shift(1) sea realmente el período anterior.

    Devuelve (parametros, residuos):
    - parametros: dict con a, b, sigma (desv. estándar de los residuos), mu = a / (1 − b),
      vida_media (en períodos) y pares_usados. mu y vida_media son nan si b no está entre 0 y 1.
    - residuos: Serie con la sorpresa de cada período (real − predicho), indexada por fecha.
    """
    pares = pd.concat({"actual": serie, "anterior": serie.shift(1)}, axis=1).dropna()
    if len(pares) < 3:
        raise ValueError(f"Muy pocos pares para estimar un AR(1): {len(pares)}")
    b, a = np.polyfit(pares["anterior"], pares["actual"], 1)
    residuos = pares["actual"] - (a + b * pares["anterior"])
    parametros = {
        "a": float(a),
        "b": float(b),
        "sigma": float(residuos.std()),
        "mu": float(a / (1 - b)) if 0 < b < 1 else np.nan,
        "vida_media": float(vida_media(b)),
        "pares_usados": len(pares),
    }
    return parametros, residuos


def simular_ar1(x0, a, b, sigma, shocks):
    """Simula caminos de un AR(1) a partir del último dato real x0.
    `shocks` es una matriz (períodos × caminos) de normales estándar generada afuera, para poder reutilizar
    las mismas sorpresas en varios escenarios (números aleatorios comunes).
    Devuelve una matriz del mismo tamaño: fila t = período t+1, columna = camino."""
    shocks = np.asarray(shocks, dtype=float)
    x = np.empty_like(shocks)
    x[0] = a + b * x0 + sigma * shocks[0]
    for t in range(1, len(shocks)):
        x[t] = a + b * x[t - 1] + sigma * shocks[t]
    return x


def matriz_definida_positiva(correlacion, minimo=1e-6):
    """Devuelve la matriz de correlación lista para Cholesky. Si tiene valores propios <= 0 (pasa con
    correlaciones calculadas por pares con huecos distintos), los sube a `minimo` y renormaliza la diagonal a 1."""
    C = np.asarray(correlacion, dtype=float)
    valores, vectores = np.linalg.eigh(C)
    if valores.min() > 0:
        return C
    C = vectores @ np.diag(np.clip(valores, minimo, None)) @ vectores.T
    d = np.sqrt(np.diag(C))
    return C / np.outer(d, d)


def shocks_correlacionados(correlacion, shocks_independientes):
    """Mezcla sorpresas independientes para que tengan la correlación pedida (Cholesky: C = L · Lᵀ).

    - correlacion: matriz (k × k) en el mismo orden que shocks_independientes.
    - shocks_independientes: lista de k matrices (períodos × caminos) de normales estándar.
    Como L es triangular inferior, la primera variable queda idéntica a su sorpresa original, y cada una de
    las siguientes se mezcla solo con las anteriores. Si las primeras variables tienen correlación 0 entre sí,
    todas ellas quedan idénticas (así se reutilizan sorpresas de simulaciones anteriores).
    Devuelve una lista de k matrices correlacionadas, en el mismo orden."""
    C = matriz_definida_positiva(correlacion)
    L = np.linalg.cholesky(C)
    Z = np.stack([np.asarray(s, dtype=float) for s in shocks_independientes])   # (k, períodos, caminos)
    mezcladas = np.tensordot(L, Z, axes=([1], [0]))
    return list(mezcladas)


def calcular_percentiles(matriz, fechas, percentiles=PERCENTILES):
    """Resume los caminos de cada fila (período) en percentiles.
    Devuelve un DataFrame indexado por `fechas`, con columnas p5, p25, p50, p75, p95 (según `percentiles`)."""
    tabla = pd.DataFrame(np.asarray(matriz), index=fechas).quantile(list(percentiles), axis=1).T
    tabla.columns = [f"p{round(p * 100)}" for p in percentiles]
    return tabla