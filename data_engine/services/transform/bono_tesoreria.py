"""
bono_tesoreria.py (transform)

Lee la respuesta de la DIPRES a la solicitud SAIP 4194 (Excel con hojas Diccionario, Detalle, Stocks y Salida)
y arma dos listas de registros:
- movimientos: una fila por bono, fecha y tipo de movimiento distinto de cero (BonoTesoreriaMovimiento).
- stocks: una fila por bono y año, con stock inicial y final (BonoTesoreriaStock).

Particularidades de la fuente (revisadas a mano):
- En "Detalle", el stock inicial viene solo en la PRIMERA fila de cada bono en cada año; las demás filas
  del mismo año traen 0. Por eso el stock final se calcula agregando por bono y año, no fila a fila.
- Las filas con fecha "s/m en AAAA" son bonos sin movimientos ese año: solo aportan el stock.
- "Stock Final" es una fórmula de Excel: no se usa como dato, se recalcula y se compara.
- Montos en unidades de la moneda (no millones). El valor presente (VP) está en pesos para BTP/BTU
  y en dólares para los CHI.

Validaciones (lanzan error si fallan):
1. Columnas de "Detalle" iguales a las esperadas.
2. Ningún movimiento en filas "s/m" y ningún stock final negativo.
3. Stock final recalculado = suma de la columna "Stock Final" de la fuente, por bono y año.
4. Cadena: el stock final de un año = el stock inicial del año siguiente, para cada bono.
5. Totales por moneda y año = hoja "Stocks" de la DIPRES.
"""

import logging
import re
from decimal import ROUND_HALF_UP, Decimal

import openpyxl
import pandas as pd

from data_engine.models.bono_tesoreria_movimiento import MonedaBono, TipoMovimientoBono

logger = logging.getLogger(__name__)

DOS_DECIMALES = Decimal("0.01")
TOLERANCIA = 1.0   # una unidad de la moneda: diferencias menores son redondeo

COLUMNAS_DETALLE = [
    "Fecha Ejecución", "Año Vcto", "Moneda", "Nemotécnico", "Stock Inicial",
    "Emisiones Caja", "Emisiones Caja VP", "Emisiones Intercambio", "Emisiones Intercambio VP",
    "Emisiones Recompra", "Emisiones Recompra VP", "Amortizaciones Regulares",
    "Amortizaciones Recompra", "Amortizaciones Recompra VP",
    "Amortizaciones Intercambio", "Amortizaciones Intercambio VP", "Stock Final",
]

# tipo de movimiento -> (columna nominal, columna VP o None, signo en el stock)
MOVIMIENTOS = {
    TipoMovimientoBono.EMISION_CAJA: ("Emisiones Caja", "Emisiones Caja VP", +1),
    TipoMovimientoBono.EMISION_INTERCAMBIO: ("Emisiones Intercambio", "Emisiones Intercambio VP", +1),
    TipoMovimientoBono.EMISION_RECOMPRA: ("Emisiones Recompra", "Emisiones Recompra VP", +1),
    TipoMovimientoBono.AMORTIZACION_REGULAR: ("Amortizaciones Regulares", None, -1),
    TipoMovimientoBono.AMORTIZACION_RECOMPRA: ("Amortizaciones Recompra", "Amortizaciones Recompra VP", -1),
    TipoMovimientoBono.AMORTIZACION_INTERCAMBIO: ("Amortizaciones Intercambio", "Amortizaciones Intercambio VP", -1),
}
MONEDAS = {"CLP": MonedaBono.CLP, "UF": MonedaBono.UF, "USD": MonedaBono.USD, "EUR": MonedaBono.EUR}
PATRON_SIN_MOVIMIENTO = re.compile(r"^s/m en (\d{4})$")


def _a_decimal(valor):
    return Decimal(str(valor)).quantize(DOS_DECIMALES, rounding=ROUND_HALF_UP)


def _moneda_liquidacion(nemotecnico):
    """El VP está en pesos para BTP y BTU, y en dólares para los bonos externos (CHI)."""
    return MonedaBono.USD if nemotecnico.startswith("CHI") else MonedaBono.CLP


def _leer_detalle(ruta):
    detalle = pd.read_excel(ruta, sheet_name="Detalle")
    if list(detalle.columns) != COLUMNAS_DETALLE:
        raise ValueError(f"Columnas de 'Detalle' distintas a las esperadas: {list(detalle.columns)}")

    detalle["Nemotécnico"] = detalle["Nemotécnico"].astype(str).str.strip()
    detalle["Moneda"] = detalle["Moneda"].astype(str).str.strip().str.upper()
    desconocidas = set(detalle["Moneda"]) - set(MONEDAS)
    if desconocidas:
        raise ValueError(f"Monedas no reconocidas en 'Detalle': {desconocidas}")

    # Fecha: datetime para filas con movimiento; texto "s/m en AAAA" para filas sin movimiento
    texto = detalle["Fecha Ejecución"].astype(str).str.strip()
    sin_mov = texto.str.extract(PATRON_SIN_MOVIMIENTO)[0]
    detalle["sin_movimiento"] = sin_mov.notna()
    detalle["fecha"] = pd.to_datetime(detalle["Fecha Ejecución"].where(~detalle["sin_movimiento"]))
    detalle["anio"] = detalle["fecha"].dt.year.where(~detalle["sin_movimiento"], pd.to_numeric(sin_mov))
    if detalle["anio"].isna().any():
        raise ValueError("Hay filas de 'Detalle' sin fecha ni marca 's/m en AAAA'")
    detalle["anio"] = detalle["anio"].astype(int)

    numericas = COLUMNAS_DETALLE[4:]
    detalle[numericas] = detalle[numericas].fillna(0).astype(float)
    return detalle


def armar_movimientos(detalle):
    """Una fila por bono, fecha y tipo de movimiento distinto de cero."""
    columnas_nominales = [nominal for nominal, _, _ in MOVIMIENTOS.values()]
    con_mov_en_sm = detalle.loc[detalle["sin_movimiento"], columnas_nominales].abs().sum(axis=1) > 0
    if con_mov_en_sm.any():
        raise ValueError(f"Hay {con_mov_en_sm.sum()} filas 's/m' con movimientos distintos de cero")

    registros = []
    for _, fila in detalle[~detalle["sin_movimiento"]].iterrows():
        nemotecnico = fila["Nemotécnico"]
        for tipo, (col_nominal, col_vp, _) in MOVIMIENTOS.items():
            nominal = fila[col_nominal]
            if nominal == 0:
                continue
            registros.append({
                "nemotecnico": nemotecnico,
                "moneda": MONEDAS[fila["Moneda"]],
                "anio_vencimiento": int(fila["Año Vcto"]),
                "fecha": fila["fecha"].date(),
                "anio": int(fila["anio"]),
                "tipo_movimiento": tipo,
                "monto_nominal": _a_decimal(nominal),
                "monto_liquidacion": _a_decimal(fila[col_vp]) if col_vp else None,
                "moneda_liquidacion": _moneda_liquidacion(nemotecnico),
            })
    return registros


def armar_stocks(detalle):
    """Una fila por bono y año: stock inicial (primera fila del año) y stock final recalculado.
    Valida contra la columna "Stock Final" de la fuente, que el stock no sea negativo y la cadena entre años."""
    detalle = detalle.copy()
    detalle["neto"] = sum(signo * detalle[col] for col, _, signo in MOVIMIENTOS.values())

    grupos = detalle.groupby(["Nemotécnico", "anio"], sort=True)
    stocks = grupos.agg(
        moneda=("Moneda", "first"),
        anio_vencimiento=("Año Vcto", "first"),
        stock_inicial=("Stock Inicial", "first"),   # solo la primera fila del año lo trae
        neto=("neto", "sum"),
        stock_final_fuente=("Stock Final", "sum"),  # la fórmula de la fuente suma fila a fila
        stock_inicial_otras=("Stock Inicial", lambda s: s.iloc[1:].abs().sum()),
    ).reset_index()

    if (stocks["stock_inicial_otras"] > TOLERANCIA).any():
        raise ValueError("Hay stock inicial en filas que no son la primera del año: revisar la fuente")

    stocks["stock_final"] = stocks["stock_inicial"] + stocks["neto"]
    descuadre = (stocks["stock_final"] - stocks["stock_final_fuente"]).abs()
    if (descuadre > TOLERANCIA).any():
        raise ValueError(f"Stock final recalculado distinto al de la fuente en {int((descuadre > TOLERANCIA).sum())} casos")
    if (stocks["stock_final"] < -TOLERANCIA).any():
        raise ValueError("Hay stocks finales negativos")

    # Cadena: el stock final de un año debe ser el stock inicial del año siguiente (si el bono sigue apareciendo)
    stocks = stocks.sort_values(["Nemotécnico", "anio"])
    siguiente = stocks.groupby("Nemotécnico").shift(-1)
    consecutivo = siguiente["anio"] == stocks["anio"] + 1
    cortes = consecutivo & ((stocks["stock_final"] - siguiente["stock_inicial"]).abs() > TOLERANCIA)
    if cortes.any():
        raise ValueError(f"La cadena de stocks se corta en {int(cortes.sum())} casos (final ≠ inicial del año siguiente)")

    return stocks


def validar_contra_hoja_stocks(ruta, stocks):
    """Compara el stock final por moneda y año con la hoja "Stocks" de la DIPRES (valores calculados por Excel).
    La hoja trae una fila "Denominada en CLP/UF/USD/EUR" y una columna por año (2013 = stock inicial de 2014)."""
    hoja = openpyxl.load_workbook(ruta, data_only=True, read_only=True)["Stocks"]
    filas = list(hoja.iter_rows(min_row=1, max_row=12, values_only=True))
    encabezado = next(f for f in filas if f[1] == "Deuda")
    anios = [a for a in encabezado[2:] if isinstance(a, int)]

    oficial = {}
    for fila in filas:
        if isinstance(fila[1], str) and fila[1].startswith("Denominada en "):
            moneda = MONEDAS[fila[1].replace("Denominada en ", "").strip()]
            for anio, valor in zip(anios, fila[2:2 + len(anios)]):
                oficial[(moneda, anio)] = float(valor or 0)

    stocks = stocks.assign(moneda_codigo=stocks["moneda"].map(MONEDAS))
    nuestro = stocks.groupby(["moneda_codigo", "anio"])["stock_final"].sum().to_dict()
    inicial_2014 = stocks[stocks["anio"] == min(stocks["anio"])].groupby("moneda_codigo")["stock_inicial"].sum()
    for moneda, valor in inicial_2014.items():
        nuestro[(moneda, min(stocks["anio"]) - 1)] = valor

    diferencias = {
        clave: (nuestro.get(clave, 0.0), valor) for clave, valor in oficial.items()
        if abs(nuestro.get(clave, 0.0) - valor) > TOLERANCIA
    }
    if diferencias:
        raise ValueError(f"Totales por moneda distintos a la hoja 'Stocks': {diferencias}")
    logger.info("Totales por moneda calzan con la hoja 'Stocks' (%s combinaciones moneda-año)", len(oficial))


def transformar(ruta):
    """Devuelve {"movimientos": [...], "stocks": [...]}, listas de dicts listas para el repository."""
    detalle = _leer_detalle(ruta)
    movimientos = armar_movimientos(detalle)
    stocks = armar_stocks(detalle)
    validar_contra_hoja_stocks(ruta, stocks)

    registros_stock = [
        {
            "nemotecnico": fila["Nemotécnico"],
            "moneda": MONEDAS[fila["moneda"]],
            "anio_vencimiento": int(fila["anio_vencimiento"]),
            "anio": int(fila["anio"]),
            "stock_inicial": _a_decimal(fila["stock_inicial"]),
            "stock_final": _a_decimal(fila["stock_final"]),
        }
        for _, fila in stocks.iterrows()
    ]
    logger.info("Bonos de Tesorería (DIPRES): %s movimientos, %s stocks bono-año",
                len(movimientos), len(registros_stock))
    return {"movimientos": movimientos, "stocks": registros_stock}