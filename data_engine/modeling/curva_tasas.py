"""Curva local de tasas (bonos en UF y en pesos): empalmes históricos, factores, spreads por plazo,
armado de la curva simulada y precio de un bono.
Origen: notebooks 003_modelo_tasas (celda 4 y partes A, E1 y E3b) y 002_dinamica_deuda (celda 17).
Recibe la tabla ancha de series.tasas_mensuales(); no depende de Django.
"""
import numpy as np
import pandas as pd

# Columnas de la tabla ancha de tasas (nombres tal cual vienen de la base)
UF = {5: "Bono en UF a 5 años", 10: "Bono en UF a 10 años", 20: "Bono en UF a 20 años", 30: "Bono en UF a 30 años"}
PESOS = {5: "Bono en pesos a 5 años", 10: "Bono en pesos a 10 años"}
TPM_NOMINAL = "TPM nominal"

# Spreads modelados: nombre -> (columna del plazo, columna de 10 años de la misma moneda)
SPREADS = {
    "UF 5 − 10": (UF[5], UF[10]),
    "UF 20 − 10": (UF[20], UF[10]),
    "UF 30 − 10": (UF[30], UF[10]),
    "pesos 5 − 10": (PESOS[5], PESOS[10]),
}
PLAZOS = (5, 10, 20, 30)


def tasa_real_empalmada(tasas):
    """Tasas reales largas continuas (1992-), empalmando los PRC del Banco Central con los bonos en UF:
    - real_20: PRC a 20 años hasta ago-2002 + bono en UF a 20 años desde sep-2002 (sin hueco).
    - real_10: PRC a 10 años hasta jul-2001 + bono en UF a 10 años desde sep-2002; el hueco intermedio se
      rellena con el promedio de los PRC a 8 y 20 años, corregido por la diferencia típica entre el PRC
      a 10 años y ese promedio.
    Devuelve un DataFrame con columnas "Real 10 años (empalmada)" y "Real 20 años (empalmada)"."""
    real_20 = tasas["PRC en UF a 20 años"].combine_first(tasas[UF[20]])
    prc_medio = (tasas["PRC en UF a 8 años"] + tasas["PRC en UF a 20 años"]) / 2
    diferencia_10 = (tasas["PRC en UF a 10 años"] - prc_medio).dropna()
    real_10 = tasas["PRC en UF a 10 años"].combine_first(tasas[UF[10]])
    relleno = (prc_medio + diferencia_10.mean()).where(tasas.index >= pd.Timestamp("2001-08-01"))
    return pd.DataFrame({
        "Real 10 años (empalmada)": real_10.fillna(relleno),
        "Real 20 años (empalmada)": real_20,
    })


def armar_factores(tasas, desde="2004-07", hasta=None):
    """Los tres factores de la curva, mensuales:
    - nivel: tasa real a 10 años (empalmada; desde 2002 es el bono en UF a 10 años)
    - inflacion_implicita: bono en pesos a 10 años − bono en UF a 10 años (compensación inflacionaria)
    - tpm: TPM nominal"""
    factores = pd.DataFrame({
        "nivel": tasa_real_empalmada(tasas)["Real 10 años (empalmada)"],
        "inflacion_implicita": tasas[PESOS[10]] - tasas[UF[10]],
        "tpm": tasas[TPM_NOMINAL],
    })
    return factores.loc[desde:hasta]


def calcular_spreads(tasas):
    """Spreads por plazo (tasa del plazo − tasa a 10 años de la misma moneda), en puntos porcentuales."""
    return pd.DataFrame({nombre: tasas[plazo] - tasas[diez] for nombre, (plazo, diez) in SPREADS.items()})


def armar_curva(uf10, pesos10, inflacion_implicita, spreads_simulados):
    """Arma la curva local simulada a partir de matrices (períodos × caminos):
      UF 5/20/30  = UF 10 + spread del plazo
      pesos 5     = pesos 10 + spread 5 − 10 en pesos
      pesos 20/30 = UF 20/30 + inflación implícita (supuesto: misma compensación inflacionaria que a 10 años,
                    porque no hay datos de bonos en pesos a más de 10 años)
    `spreads_simulados` es un dict con las claves de SPREADS. Devuelve {"UF 5": matriz, ..., "pesos 30": matriz}."""
    uf20 = uf10 + spreads_simulados["UF 20 − 10"]
    uf30 = uf10 + spreads_simulados["UF 30 − 10"]
    return {
        "UF 5": uf10 + spreads_simulados["UF 5 − 10"],
        "UF 10": uf10,
        "UF 20": uf20,
        "UF 30": uf30,
        "pesos 5": pesos10 + spreads_simulados["pesos 5 − 10"],
        "pesos 10": pesos10,
        "pesos 20": uf20 + inflacion_implicita,
        "pesos 30": uf30 + inflacion_implicita,
    }


def precio_bono(cupon_pct, tasa_pct, anios):
    """Precio por cada 100 de carátula de un bono con cupones semestrales y capital al final (bullet).
    cupon_pct y tasa_pct en % anual; anios = plazo residual. Cupón 0 = bono cupón cero.
    Si la tasa es igual al cupón, el precio es 100 (bono a la par)."""
    c, y, m = cupon_pct / 100, tasa_pct / 100, max(anios, 0) * 2
    if m == 0:
        return 100.0
    if abs(y) < 1e-12:
        return 100 * (c / 2 * m + 1)
    descuento = (1 + y / 2) ** (-m)
    return 100 * ((c / 2) / (y / 2) * (1 - descuento) + descuento)