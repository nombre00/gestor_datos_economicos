"""Lectura de series desde la base de datos, listas para modelar.

Es el único módulo de modeling/ que importa modelos de Django. Devuelve objetos de pandas con floats
(no Decimal), indexados por año (series anuales) o por el primer día del mes (series mensuales).
Origen: notebooks 002_dinamica_deuda (celdas 2, 3, 10 y 13) y 003_modelo_tasas (celda 2).
"""
import numpy as np
import pandas as pd

from data_engine.models import (
    ComposicionDeudaMoneda,
    CuentaNacionalGasto,
    EstadoOperacionesGobiernoCentral,
    IndicadorEconomico,
    SerieHistoricaDeuda,
    TasaInteresMercado,
)
from data_engine.models.cuenta_nacional_gasto import CLAVE_PIB, MedidaCuentaNacional
from data_engine.models.estado_operaciones_gobierno_central import (
    CONCEPTO_BALANCE,
    CONCEPTO_INTERESES,
    UnidadEstadoOperaciones,
)
from data_engine.models.indicador_economico import Indicador

# Conceptos de financiamiento de la DIPRES (ruta jerárquica del Estado de Operaciones)
PASIVOS = "PASIVOS NETOS INCURRIDOS"
PASIVOS_EXTERNOS = f"{PASIVOS} > Endeudamiento Externo Neto"
PASIVOS_INTERNOS = f"{PASIVOS} > Endeudamiento Interno Neto"
BONO_RECONOCIMIENTO = f"{PASIVOS} > Bono de Reconocimiento"


# ----------------------------------------------------------------------------------------------
# Series anuales (notebook 002)
# ----------------------------------------------------------------------------------------------

def deuda_anual(tipo=SerieHistoricaDeuda.TipoDeuda.BRUTA, moneda=SerieHistoricaDeuda.Moneda.CLP):
    """Deuda de Hacienda por año (sin cortes parciales): columnas monto_millones y pct_pib (en %)."""
    filas = (
        SerieHistoricaDeuda.objects
        .filter(tipo_deuda=tipo, moneda=moneda, es_corte_parcial=False)
        .order_by("anio")
        .values("anio", "monto_millones", "pct_pib")
    )
    tabla = pd.DataFrame(filas).set_index("anio")
    if tabla.index.duplicated().any():
        raise ValueError(f"Hay más de una fila por año para deuda {tipo} en {moneda}")
    return pd.DataFrame({
        "monto_millones": tabla["monto_millones"].astype(float),
        "pct_pib": tabla["pct_pib"].astype(float) * 100,   # en la base es fracción
    })


def serie_dipres(concepto, unidad=UnidadEstadoOperaciones.NOMINAL):
    """Serie anual de un concepto del Estado de Operaciones de la DIPRES (años sin dato se omiten)."""
    filas = EstadoOperacionesGobiernoCentral.objects.serie(concepto, unidad)
    return pd.Series({f["anio"]: float(f["valor"]) for f in filas if f["valor"] is not None}, dtype=float)


def serie_pib(medida=MedidaCuentaNacional.NOMINAL):
    """PIB anual en millones de pesos (la base lo guarda en miles de millones)."""
    filas = CuentaNacionalGasto.objects.serie(CLAVE_PIB, medida)
    return pd.Series({f["anio"]: float(f["valor"]) * 1000 for f in filas}, dtype=float)


def tabla_base_deuda(desde=1996, hasta=2024):
    """Tabla anual para la dinámica de la deuda, en millones de pesos (salvo el % del PIB de Hacienda):
    deuda bruta, deuda/PIB de Hacienda, intereses y balance (DIPRES), PIB nominal y real (Banco Central)."""
    bruta = deuda_anual()
    base = pd.DataFrame({
        "deuda": bruta["monto_millones"],
        "deuda_pct_pib_hacienda": bruta["pct_pib"],
        "intereses": serie_dipres(CONCEPTO_INTERESES),
        "balance": serie_dipres(CONCEPTO_BALANCE),
        "pib_nominal": serie_pib(MedidaCuentaNacional.NOMINAL),
        "pib_real": serie_pib(MedidaCuentaNacional.REAL),
    }).loc[desde:hasta]
    base.index.name = "anio"
    return base


def financiamiento_dipres(anios):
    """Series de financiamiento de la DIPRES alineadas con `anios` (años sin dato = 0), en millones de pesos:
    pasivos_total, pasivos_deuda (endeudamiento externo + interno neto) y bono_reconocimiento."""
    def completa(concepto):
        return serie_dipres(concepto).reindex(anios).fillna(0)

    return pd.DataFrame({
        "pasivos_total": completa(PASIVOS),
        "pasivos_deuda": completa(PASIVOS_EXTERNOS) + completa(PASIVOS_INTERNOS),
        "bono_reconocimiento": completa(BONO_RECONOCIMIENTO),
    }, index=anios)


def valor_cierre(indicador, fecha):
    """Último valor publicado del indicador (UF, dólar, euro) en o antes de `fecha`, como float."""
    registro = IndicadorEconomico.objects.valor_al(indicador, fecha)
    if registro is None:
        raise ValueError(f"No hay {indicador} en o antes de {fecha}")
    return float(registro.valor)


def deuda_por_moneda_usd():
    """Deuda bruta al cierre de cada año por grupo de moneda (pesos, uf, euros, dolares), en millones de USD.
    Las monedas menores (yen, unidades BID/BIRF, otras) se agrupan con el dólar.
    Devuelve (tabla, fechas_corte) para poder buscar los tipos de cambio de cierre."""
    comp = pd.DataFrame(
        ComposicionDeudaMoneda.objects.filter(es_corte_parcial=False)
        .values("anio", "fecha_corte", "categoria", "monto_millones")
    )
    comp["monto_millones"] = comp["monto_millones"].astype(float)
    comp["grupo"] = comp["categoria"].map({"pesos": "pesos", "uf": "uf", "euros": "euros"}).fillna("dolares")
    tabla = comp.pivot_table(index="anio", columns="grupo", values="monto_millones", aggfunc="sum")
    fechas_corte = comp.groupby("anio")["fecha_corte"].first()
    return tabla, fechas_corte


def tipos_cambio_cierre(fechas):
    """Dólar, euro y UF (pesos por unidad) en cada fecha de `fechas` (Serie indexada por año)."""
    return pd.DataFrame({
        "dolar": [valor_cierre(Indicador.DOLAR, f) for f in fechas],
        "euro": [valor_cierre(Indicador.EURO, f) for f in fechas],
        "uf": [valor_cierre(Indicador.UF, f) for f in fechas],
    }, index=fechas.index)


# ----------------------------------------------------------------------------------------------
# Series mensuales (notebook 003)
# ----------------------------------------------------------------------------------------------

def inflacion_12m_desde_uf():
    """Inflación de 12 meses (%) calculada con la UF del día 9 de cada mes.
    La UF del 9 del mes m+1 refleja el IPC del mes m-1, así que la inflación del mes k es
    UF(9 de k+2) / UF(9 de k-10) - 1. Índice: primer día del mes."""
    uf = pd.DataFrame(
        IndicadorEconomico.objects.filter(indicador=Indicador.UF, fecha__day=9).values("fecha", "valor")
    )
    uf["fecha"] = pd.to_datetime(uf["fecha"]).dt.to_period("M").dt.to_timestamp()
    uf = uf.set_index("fecha")["valor"].astype(float).sort_index().asfreq("MS")
    return ((uf.shift(-2) / uf.shift(10) - 1) * 100).rename("Inflación 12m")


def tasas_mensuales(con_inflacion=True):
    """Tabla ancha de TasaInteresMercado: una fila por mes (primer día) y una columna por serie, con los
    nombres de la base ("Bono en UF a 10 años", ...). La TPM se separa en "TPM real" (1997-jul 2001) y
    "TPM nominal" (sep 2001-). Con con_inflacion=True agrega la columna "Inflación 12m"."""
    crudo = pd.DataFrame(TasaInteresMercado.objects.values("fecha", "nombre", "tipo", "valor"))
    crudo["valor"] = crudo["valor"].astype(float)
    crudo["fecha"] = pd.to_datetime(crudo["fecha"])
    crudo["serie"] = np.where(
        crudo["nombre"] == "Tasa de política monetaria", "TPM " + crudo["tipo"], crudo["nombre"]
    )
    tasas = crudo.pivot(index="fecha", columns="serie", values="valor").asfreq("MS")
    if con_inflacion:
        tasas["Inflación 12m"] = inflacion_12m_desde_uf().reindex(tasas.index)
    return tasas