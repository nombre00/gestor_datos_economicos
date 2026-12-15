import logging
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pandas as pd

from data_engine.models.cuenta_nacional_gasto import MedidaCuentaNacional as Medida

logger = logging.getLogger(__name__)

SEIS_DECIMALES = Decimal("0.000001")
MEDIDA_POR_LETRA = {"N": Medida.NOMINAL, "R": Medida.REAL}
# 9.a parte del código: 0 = serie original, 1 = desestacionalizada
AJUSTE_POR_DIGITO = {"0": False, "1": True}
NOMBRES = {
    (Medida.NOMINAL, False): "PIB a precios corrientes",
    (Medida.REAL, False): "PIB volumen a precios del año anterior encadenado",
    (Medida.REAL, True): "PIB volumen a precios del año anterior encadenado, desestacionalizado",
}
# La suma anual de la serie desestacionalizada debe parecerse a la de la original (en 1996-2025
# la diferencia máxima fue 0,31%). Más que esto indica un archivo raro.
TOLERANCIA_DESESTACIONALIZADA = 0.01


def _a_decimal(valor):
    return Decimal(str(valor)).quantize(SEIS_DECIMALES, rounding=ROUND_HALF_UP)


def _trimestre(columna):
    """La BDE rotula cada trimestre con su último mes (1996-03-01 = I.1996).
    Devolvemos (anio, trimestre, fecha del primer día del trimestre)."""
    trimestre = (columna.month - 1) // 3 + 1
    return columna.year, trimestre, date(columna.year, 3 * (trimestre - 1) + 1, 1)


def _clasificar(codigo):
    """F032.PIB.FLU.R.CLP.EP18.Z.Z.1.T -> (medida, desestacionalizado)."""
    partes = codigo.split(".")
    if len(partes) != 10 or partes[1] != "PIB" or partes[-1] != "T":
        raise ValueError(f"Código no reconocido como PIB trimestral: {codigo!r}")
    if partes[3] not in MEDIDA_POR_LETRA or partes[8] not in AJUSTE_POR_DIGITO:
        raise ValueError(f"Medida o ajuste no reconocido en el código {codigo!r}")
    return MEDIDA_POR_LETRA[partes[3]], AJUSTE_POR_DIGITO[partes[8]]


def leer_archivo(ruta):
    """El Excel de la BDE (PIB total, trimestral) -> lista de dicts (una fila por trimestre y serie).
    La hoja del cuadro se llama "Cuadro N", así que se lee la primera hoja por posición."""
    cuadro = pd.read_excel(ruta, sheet_name=0, header=2)
    series = pd.read_excel(ruta, sheet_name="Series")

    cuadro = cuadro.dropna(subset=["Reg"]).reset_index(drop=True)
    if len(cuadro) != len(series):
        raise ValueError(
            f"{ruta.name}: {len(cuadro)} filas en Cuadro vs {len(series)} en Series"
        )

    columnas = [c for c in cuadro.columns if hasattr(c, "year")]
    periodos = [_trimestre(c)[:2] for c in columnas]
    if len(set(periodos)) != len(periodos):
        raise ValueError(
            f"{ruta.name}: hay trimestres repetidos en las columnas; ¿se exportó mensual?"
        )
    if len({c.year for c in columnas}) == len(columnas):
        raise ValueError(f"{ruta.name}: una columna por año; ¿se exportó anual en vez de trimestral?")

    registros = []
    for i, fila in cuadro.iterrows():
        codigo = str(series.at[i, "Serie"]).strip()
        medida, desestacionalizado = _clasificar(codigo)
        for col in columnas:
            valor = fila[col]
            if pd.isna(valor):
                continue
            anio, trimestre, fecha = _trimestre(col)
            registros.append({
                "fecha": fecha,
                "anio": anio,
                "trimestre": trimestre,
                "codigo": codigo,
                "medida": medida,
                "desestacionalizado": desestacionalizado,
                "nombre": NOMBRES[(medida, desestacionalizado)],
                "valor": _a_decimal(valor),
            })

    return registros


def _validar(registros):
    """Controles de calidad:
    1. Que estén las tres series esperadas.
    2. Valores positivos.
    3. En cada año completo, la suma de la real desestacionalizada se parece a la real original."""
    combinaciones = {(r["medida"], r["desestacionalizado"]) for r in registros}
    faltantes = set(NOMBRES) - combinaciones
    if faltantes:
        logger.warning("Faltan series del PIB trimestral: %s", faltantes)

    for r in registros:
        if r["valor"] <= 0:
            logger.warning("PIB no positivo: %s %s-T%s = %s", r["codigo"], r["anio"], r["trimestre"], r["valor"])

    sumas = defaultdict(lambda: defaultdict(list))   # anio -> desestacionalizado -> valores reales
    for r in registros:
        if r["medida"] == Medida.REAL:
            sumas[r["anio"]][r["desestacionalizado"]].append(float(r["valor"]))
    for anio, por_ajuste in sorted(sumas.items()):
        original, desest = por_ajuste.get(False, []), por_ajuste.get(True, [])
        if len(original) != 4 or len(desest) != 4:
            continue   # año incompleto (el último publicado)
        diferencia = sum(desest) / sum(original) - 1
        if abs(diferencia) > TOLERANCIA_DESESTACIONALIZADA:
            logger.warning(
                "PIB real %s: la suma desestacionalizada difiere %.2f%% de la original",
                anio, 100 * diferencia,
            )


def transformar(rutas):
    """Los Excel del PIB trimestral -> lista única de registros. Una serie no puede venir en dos archivos."""
    registros, codigos_vistos = [], {}
    for ruta in rutas:
        del_archivo = leer_archivo(ruta)
        for codigo in {r["codigo"] for r in del_archivo}:
            if codigo in codigos_vistos:
                raise ValueError(
                    f"La serie {codigo} viene en dos archivos: "
                    f"{codigos_vistos[codigo].name} y {ruta.name}"
                )
            codigos_vistos[codigo] = ruta
        registros.extend(del_archivo)

    _validar(registros)
    return registros