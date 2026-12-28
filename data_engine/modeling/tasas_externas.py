"""Tasas de los bonos de Chile en moneda extranjera (notebook 005_tasas_externas).

Tasa de colocación de un bono nuevo = tasa base a 10 años (Treasury para USD, zona euro para EUR)
+ spread EMBIG de Chile + ajuste por plazo (modelo M1 de la celda 6):

    tasa = base + spread_pb / 100 + C_M1 + BETA_M1 · (plazo − 10)

Estimado con 20 bonos en USD colocados entre 2017 y 2026 (sin el Global 2026 de ene-2016, atípico),
validación leave-one-out: error fuera de muestra ~0,31 pp (RUIDO_COLOCACION). Para el euro se usa el mismo
ajuste como supuesto, sin validar. No depende de Django.
"""
import numpy as np

C_M1 = -0.45            # pp: un bono a 10 años paga ~45 pb menos que Treasury 10 + EMBIG
BETA_M1 = 0.038         # pp por año de plazo sobre 10 (~4 pb por año)
RUIDO_COLOCACION = 0.31  # pp: error típico fuera de muestra del modelo (lo que el modelo no explica)


def tasa_bono_nuevo(base, spread_pb, plazo, ruido=None, sigma_ruido=RUIDO_COLOCACION):
    """Tasa (%) de un bono nuevo de Chile en moneda extranjera.
    - base: tasa a 10 años de la moneda (%), escalar o matriz de caminos.
    - spread_pb: spread EMBIG de Chile en puntos base, mismo tamaño que base.
    - plazo: años al vencimiento del bono nuevo.
    - ruido: normales estándar (mismo tamaño) para el error propio de cada colocación; None = sin ruido."""
    tasa = np.asarray(base, dtype=float) + np.asarray(spread_pb, dtype=float) / 100 + C_M1 + BETA_M1 * (plazo - 10)
    if ruido is not None:
        tasa = tasa + sigma_ruido * np.asarray(ruido, dtype=float)
    return tasa


def tipo_cambio_simulado(valor_inicial, depreciacion_anual_pct, sigma_mensual_pct, shocks):
    """Caminos del tipo de cambio (pesos por unidad) como paseo aleatorio en logaritmos:
    log TC_t = log TC_(t-1) + depreciación/1200 + sigma/100 · e_t. `shocks`: matriz (meses × caminos)."""
    shocks = np.asarray(shocks, dtype=float)
    log_cambio = depreciacion_anual_pct / 1200 + sigma_mensual_pct / 100 * shocks
    return valor_inicial * np.exp(np.cumsum(log_cambio, axis=0))