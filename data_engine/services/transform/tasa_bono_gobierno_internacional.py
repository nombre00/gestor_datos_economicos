import logging
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pandas as pd

logger = logging.getLogger(__name__)

SEIS_DECIMALES = Decimal("0.000001")
# 4.a parte del código F019.TBG.TAS.<país>.M -> (ISO alfa-3, nombre)
PAISES = {
    "10": ("USA", "Estados Unidos"),
    "20": ("EUR", "Zona euro"),
    "30": ("JPN", "Japón"),
    "UK": ("GBR", "Reino Unido"),
    "BRA": ("BRA", "Brasil"),
    "COL": ("COL", "Colombia"),
    "CSU": ("KOR", "Corea del Sur"),
    "POL": ("POL", "Polonia"),
    "RCH": ("CZE", "República Checa"),
}
# Las series chilenas del cuadro (familia F022, ej. BCP a 10 años) ya están en TasaInteresMercado.
PREFIJO_CHILE = "F022."
# Rango plausible de una tasa a 10 años, en % anual (Japón tuvo tasas levemente negativas; Brasil, sobre 15%).
RANGO_PLAUSIBLE = (-2, 40)


def _a_decimal(valor):
    return Decimal(str(valor)).quantize(SEIS_DECIMALES, rounding=ROUND_HALF_UP)


def _pais(codigo):
    """F019.TBG.TAS.10.M -> ("USA", "Estados Unidos")."""
    partes = codigo.split(".")
    if len(partes) != 5 or partes[:3] != ["F019", "TBG", "TAS"] or partes[-1] != "M":
        raise ValueError(f"Código no reconocido como bono de gobierno a 10 años mensual: {codigo!r}")
    if partes[3] not in PAISES:
        raise ValueError(f"País no reconocido en el código {codigo!r}: agrégalo a PAISES")
    return PAISES[partes[3]]


def leer_archivo(ruta):
    """El Excel de la BDE ("Bonos de gobierno a diez años", mensual) -> lista de dicts (una fila por mes y país)."""
    cuadro = pd.read_excel(ruta, sheet_name=0, header=2)
    series = pd.read_excel(ruta, sheet_name="Series")

    cuadro = cuadro.dropna(subset=["Reg"]).reset_index(drop=True)
    if len(cuadro) != len(series):
        raise ValueError(f"{ruta.name}: {len(cuadro)} filas en Cuadro vs {len(series)} en Series")

    columnas = [c for c in cuadro.columns if hasattr(c, "year")]
    meses = [(c.year, c.month) for c in columnas]
    if len(set(meses)) != len(meses):
        raise ValueError(f"{ruta.name}: meses repetidos en las columnas; ¿se exportó diario?")

    registros = []
    for i, fila in cuadro.iterrows():
        codigo = str(series.at[i, "Serie"]).strip()
        if codigo.startswith(PREFIJO_CHILE):
            logger.info("Se omite %s (serie chilena, ya está en TasaInteresMercado)", codigo)
            continue
        pais, nombre_pais = _pais(codigo)
        for col in columnas:
            valor = fila[col]
            if pd.isna(valor):
                continue
            registros.append({
                "fecha": date(col.year, col.month, 1),
                "codigo": codigo,
                "pais": pais,
                "nombre_pais": nombre_pais,
                "plazo_anios": 10,
                "valor": _a_decimal(valor),
            })
    return registros


def _validar(registros):
    """Controles: valores en rango plausible y meses faltantes en medio de cada serie."""
    minimo, maximo = RANGO_PLAUSIBLE
    for r in registros:
        if not minimo <= r["valor"] <= maximo:
            logger.warning("Tasa fuera de rango: %s %s = %s", r["pais"], r["fecha"], r["valor"])

    fechas_por_pais = {}
    for r in registros:
        fechas_por_pais.setdefault(r["pais"], set()).add(r["fecha"])
    for pais, fechas in sorted(fechas_por_pais.items()):
        esperadas = len(pd.date_range(min(fechas), max(fechas), freq="MS"))
        faltantes = esperadas - len(fechas)
        if faltantes:
            logger.warning("%s: %d meses sin dato entre %s y %s", pais, faltantes, min(fechas), max(fechas))


def transformar(rutas):
    """Los Excel de tasas a 10 años -> lista única de registros. Una serie no puede venir en dos archivos."""
    registros, codigos_vistos = [], {}
    for ruta in rutas:
        del_archivo = leer_archivo(ruta)
        for codigo in {r["codigo"] for r in del_archivo}:
            if codigo in codigos_vistos:
                raise ValueError(
                    f"La serie {codigo} viene en dos archivos: {codigos_vistos[codigo].name} y {ruta.name}"
                )
            codigos_vistos[codigo] = ruta
        registros.extend(del_archivo)

    _validar(registros)
    return registros