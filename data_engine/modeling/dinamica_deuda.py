"""Dinámica de la deuda: cuánto aportó cada factor al cambio de la deuda/PIB y de qué está hecho el ajuste.
Origen: notebook 002_dinamica_deuda (celdas 5, 6, 10, 14 y 24). No depende de Django: recibe la tabla
de series.tabla_base_deuda() y las series de series.financiamiento_dipres() / deuda_por_moneda_usd().

Ecuación (todo en puntos del PIB, d = deuda/PIB en %):
    d_t − d_(t-1) = intereses + inflación + crecimiento real + déficit primario + ajuste
    intereses        =  i / (1 + γ) · d_(t-1)
    inflación        = −π · (1 + g) / (1 + γ) · d_(t-1)
    crecimiento real = −g / (1 + γ) · d_(t-1)
    déficit primario = −balance primario
con i = tasa efectiva nominal (intereses / deuda del año anterior), γ = crecimiento nominal del PIB,
g = crecimiento real y π = inflación del deflactor del PIB. El ajuste es lo que no explican los demás.
"""
import pandas as pd

COMPONENTES = ["intereses", "inflacion", "crecimiento_real", "deficit_primario"]
AJUSTES = ["aj_activos_financieros", "aj_bono_reconocimiento", "aj_valoracion"]
EFECTOS_VALORACION = ["ef_dolar", "ef_euro", "ef_uf"]

ETAPAS = {
    "1997-2007 desendeudamiento": (1997, 2007),
    "2008-2012 crisis y rebote": (2008, 2012),
    "2013-2019 bajo crecimiento": (2013, 2019),
    "2020-2024 pandemia y después": (2020, 2024),
    "1997-2024 total": (1997, 2024),
}


def descomponer(base):
    """Descompone el cambio anual de la deuda/PIB. `base` debe tener las columnas deuda, intereses,
    balance, pib_nominal y pib_real (millones de pesos), indexadas por año.
    Devuelve un DataFrame por año con: deuda_pct_pib, cambio_deuda, los 4 COMPONENTES, ajuste,
    tasa_efectiva_nominal, tasa_efectiva_real, crecimiento_real_pct y r_menos_g (estas cuatro en %)."""
    d = base["deuda"] / base["pib_nominal"] * 100
    d_ant = d.shift(1)
    gamma = base["pib_nominal"] / base["pib_nominal"].shift(1) - 1
    g = base["pib_real"] / base["pib_real"].shift(1) - 1
    pi = (1 + gamma) / (1 + g) - 1
    i_ef = base["intereses"] / base["deuda"].shift(1)
    r_ef = (1 + i_ef) / (1 + pi) - 1
    balance_primario = (base["balance"] + base["intereses"]) / base["pib_nominal"] * 100

    dinamica = pd.DataFrame({
        "deuda_pct_pib": d,
        "cambio_deuda": d - d_ant,
        "intereses": i_ef / (1 + gamma) * d_ant,
        "inflacion": -pi * (1 + g) / (1 + gamma) * d_ant,
        "crecimiento_real": -g / (1 + gamma) * d_ant,
        "deficit_primario": -balance_primario,
    })
    dinamica["ajuste"] = dinamica["cambio_deuda"] - dinamica[COMPONENTES].sum(axis=1)
    dinamica["tasa_efectiva_nominal"] = i_ef * 100
    dinamica["tasa_efectiva_real"] = r_ef * 100
    dinamica["crecimiento_real_pct"] = g * 100
    dinamica["r_menos_g"] = dinamica["tasa_efectiva_real"] - dinamica["crecimiento_real_pct"]
    return dinamica.dropna(subset=["cambio_deuda"])


def acumular_por_etapas(dinamica, columnas, etapas=ETAPAS):
    """Suma las columnas pedidas dentro de cada etapa histórica (una fila por etapa)."""
    return pd.DataFrame({
        nombre: dinamica.loc[desde:hasta, columnas].sum() for nombre, (desde, hasta) in etapas.items()
    }).T


def separar_ajuste(dinamica, base, financiamiento):
    """Divide el ajuste en tres partes, en puntos del PIB, y las agrega como columnas AJUSTES:
    - aj_activos_financieros: ahorro/desahorro del Fisco = balance + pasivos totales
    - aj_bono_reconocimiento: pasivo de la DIPRES que no está en la deuda de Hacienda (con signo −)
    - aj_valoracion: cambio de la deuda − endeudamiento neto (dólar, euro, UF, carátula vs caja, calendario)
    `financiamiento` viene de series.financiamiento_dipres(base.index).
    Lanza un error si las tres partes no suman el ajuste (diferencia > 1e-6 puntos del PIB)."""
    pib = base["pib_nominal"]
    activos = base["balance"] + financiamiento["pasivos_total"]
    valoracion = base["deuda"].diff() - financiamiento["pasivos_deuda"]

    resultado = dinamica.copy()
    resultado["aj_activos_financieros"] = (activos / pib * 100).reindex(resultado.index)
    resultado["aj_bono_reconocimiento"] = (-financiamiento["bono_reconocimiento"] / pib * 100).reindex(resultado.index)
    resultado["aj_valoracion"] = (valoracion / pib * 100).reindex(resultado.index)

    diferencia = (resultado["ajuste"] - resultado[AJUSTES].sum(axis=1)).abs().max()
    if diferencia > 1e-6:
        raise ValueError(f"Las partes del ajuste no suman el ajuste: diferencia {diferencia:.6f} puntos del PIB")
    return resultado


def separar_valoracion(dinamica, base, por_moneda_usd, cierre, desde=2006, hasta=2024):
    """Separa aj_valoracion en efecto dólar, euro y reajuste de la UF; lo que queda es el residuo.
    Cada efecto = deuda en esa moneda al inicio del año × cuánto subió su valor en pesos, en % del PIB.
    - por_moneda_usd: deuda por grupo de moneda en millones de USD (series.deuda_por_moneda_usd()).
    - cierre: dólar, euro y UF de cierre de cada año (series.tipos_cambio_cierre()).
    Devuelve un DataFrame por año con aj_valoracion, EFECTOS_VALORACION, residuo, var_dolar_pct y var_uf_pct."""
    dolar_ant = cierre["dolar"].shift(1)
    dolares_ini = por_moneda_usd["dolares"].shift(1)                                   # millones de USD
    euros_ini = (por_moneda_usd["euros"] * cierre["dolar"] / cierre["euro"]).shift(1)  # millones de EUR
    uf_ini_pesos = (por_moneda_usd["uf"] * cierre["dolar"]).shift(1)                   # millones de pesos

    efectos = pd.DataFrame({
        "ef_dolar": dolares_ini * (cierre["dolar"] - dolar_ant),
        "ef_euro": euros_ini * (cierre["euro"] - cierre["euro"].shift(1)),
        "ef_uf": uf_ini_pesos * (cierre["uf"] / cierre["uf"].shift(1) - 1),
    }).loc[desde:hasta]

    valoracion = efectos.div(base["pib_nominal"].loc[desde:hasta], axis=0) * 100
    valoracion.insert(0, "aj_valoracion", dinamica.loc[desde:hasta, "aj_valoracion"])
    valoracion["residuo"] = valoracion["aj_valoracion"] - valoracion[EFECTOS_VALORACION].sum(axis=1)
    valoracion["var_dolar_pct"] = (cierre["dolar"] / dolar_ant - 1).loc[desde:hasta] * 100
    valoracion["var_uf_pct"] = (cierre["uf"] / cierre["uf"].shift(1) - 1).loc[desde:hasta] * 100
    return valoracion


def calibrar_residuo(residuo):
    """Estadísticas del residuo (puntos del PIB por año) por período, para calibrarlo en el motor de deuda."""
    periodos = {
        "2006-2020 (normal)": residuo.loc[2006:2020],
        "2021-2024 (tasas altas)": residuo.loc[2021:2024],
        "2006-2024 (total)": residuo,
    }
    return pd.DataFrame({
        nombre: {"promedio": r.mean(), "desv_estandar": r.std(), "minimo": r.min(), "maximo": r.max(), "anios": len(r)}
        for nombre, r in periodos.items()
    }).T