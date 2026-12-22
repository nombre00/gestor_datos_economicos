import logging
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pandas as pd

logger = logging.getLogger(__name__)

CUATRO_DECIMALES = Decimal("0.0001")
# El CSV de BCRPData viene en Windows-1252 (latin-1), no en UTF-8: "Perú", "interés".
CODIFICACION = "cp1252"
MESES = {"Ene": 1, "Feb": 2, "Mar": 3, "Abr": 4, "May": 5, "Jun": 6,
         "Jul": 7, "Ago": 8, "Set": 9, "Oct": 10, "Nov": 11, "Dic": 12}
# Nombre del país en el título de la serie ("... - Spread - EMBIG Chile (pbs)") -> ISO alfa-3
PAISES = {
    "Chile": "CHL",
    "Perú": "PER",
    "America Latina": "LAT",
    "América Latina": "LAT",
    "Colombia": "COL",
    "México": "MEX",
    "Brasil": "BRA",
    "Argentina": "ARG",
    "Ecuador": "ECU",
    "Venezuela": "VEN",
}
PATRON_NOMBRE = re.compile(r"Spread\s*-\s*EMBIG\s+([^()]+?)\s*\(pbs\)")
# Un spread soberano bajo 0 o sobre 10.000 pb (100%) es un error de dato, no un default.
RANGO_PLAUSIBLE = (0, 10_000)


def _a_decimal(valor):
    return Decimal(str(valor)).quantize(CUATRO_DECIMALES, rounding=ROUND_HALF_UP)


def _fecha(texto):
    """"04Ene16" -> date(2016, 1, 4). Años de 2 dígitos: 00-69 -> 2000-2069, 70-99 -> 1970-1999."""
    texto = texto.strip()
    dia, mes, anio = int(texto[:2]), texto[2:5], int(texto[5:])
    if mes not in MESES:
        raise ValueError(f"Mes no reconocido en la fecha {texto!r}")
    return date(anio + (2000 if anio < 70 else 1900), MESES[mes], dia)


def _pais(titulo):
    """"Tasas de interés: EMBIG (...) - Spread - EMBIG Chile (pbs)" -> ("CHL", "EMBIG Chile")."""
    coincidencias = PATRON_NOMBRE.findall(titulo)
    if not coincidencias:
        raise ValueError(f"No se reconoce el país en el título {titulo!r}")
    nombre_pais = coincidencias[-1]
    if nombre_pais not in PAISES:
        raise ValueError(f"País no reconocido: {nombre_pais!r}; agrégalo a PAISES")
    return PAISES[nombre_pais], f"EMBIG {nombre_pais}"


def leer_archivo(ruta):
    """CSV de BCRPData (series diarias del EMBIG) -> lista de dicts (una fila por día y serie).
    Formato: fila 1 = códigos, fila 2 = títulos, luego "04Ene16,466.75,248.13,257.67"; "n.d." = sin dato."""
    encabezado = pd.read_csv(ruta, encoding=CODIFICACION, header=None, nrows=2)
    datos = pd.read_csv(ruta, encoding=CODIFICACION, header=None, skiprows=2, na_values=["n.d."])

    series = []
    for col in range(1, encabezado.shape[1]):
        codigo = str(encabezado.iat[0, col]).strip()
        pais, nombre = _pais(str(encabezado.iat[1, col]))
        series.append((col, codigo, pais, nombre))

    registros = []
    for _, fila in datos.iterrows():
        fecha = _fecha(str(fila[0]))
        for col, codigo, pais, nombre in series:
            valor = fila[col]
            if pd.isna(valor):
                continue
            registros.append({
                "fecha": fecha,
                "codigo": codigo,
                "pais": pais,
                "nombre": nombre,
                "valor_pb": _a_decimal(valor),
            })
    return registros


def _validar(registros):
    """Controles: valores en rango plausible y fechas repetidas por serie."""
    minimo, maximo = RANGO_PLAUSIBLE
    for r in registros:
        if not minimo <= r["valor_pb"] <= maximo:
            logger.warning("Spread fuera de rango: %s %s = %s pb", r["pais"], r["fecha"], r["valor_pb"])

    claves = [(r["fecha"], r["codigo"]) for r in registros]
    if len(claves) != len(set(claves)):
        raise ValueError("Hay fechas repetidas para una misma serie")


def transformar(rutas):
    """Los CSV del EMBIG -> lista única de registros. Una serie no puede venir en dos archivos."""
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