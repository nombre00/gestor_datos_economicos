"""Transform del dataset 14: colocaciones de Tesorería por licitación (Hacienda, "Resumen colocaciones <año>").

Fuente: hacienda.cl → Oficina de la Deuda Pública → Plan de emisión → Resumen colocaciones 2025 / 2026,
descargadas como CSV ("Resumen colocaciones 2025.csv", ...). Una fila por bono y fecha de licitación:
    Fecha Colocación; Bono; Nemo; ISIN; Vencimiento; Colocado (Moneda Original)

Montos en UNIDADES de la moneda original: pesos para BTP y Letras, UF para BTU, dólares/euros/francos para los
globales. A diferencia de BonoLocal (que describe cada bono una sola vez), aquí aparecen todas las REAPERTURAS.

Problemas del CSV de Hacienda que se resuelven aquí:
- Comillas mal cerradas: en 2025 cada fecha viene precedida de un salto de línea dentro de comillas, y en 2026 el
  monto queda en el mismo campo entre comillas que la fecha de la fila siguiente. Por eso no se usa un lector CSV:
  se quitan todas las comillas y se lee línea a línea, separando por ";".
- Meses escritos de dos formas ("sep" y "sept"), espacios sobrantes en ISIN, vencimiento y monto.
- Globales sin nemotécnico ("n.a."): se arma "CHI <cupón> <dd/mm/aa>" con el cupón del nombre ("EUR 3,375 2032").
- ISIN repetidos por error entre bonos locales distintos: para los locales la clave es el nemotécnico, no el ISIN.
"""
import logging
import re
from datetime import date
from decimal import Decimal

logger = logging.getLogger(__name__)

MESES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7,
         "ago": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dic": 12}
PATRON_FECHA = re.compile(r"^(\d{1,2})-([a-z]+)-(\d{2})$")
PATRON_LOCAL = re.compile(r"^(BTP|BTU)\d{7}$")
PATRON_GLOBAL = re.compile(r"^(USD|EUR|CHF|JPY)\s+([\d,]+)\s+(\d{4})$")
SIN_NEMO = {"n.a.", "n.a", "na", ""}

# Correcciones de errores de tipeo en la tabla de Hacienda, con su justificación.
# 15-abr-25 BTP-2029: la tabla dice 80.000.000 pesos (80 millones), pero todas las demás licitaciones del
# BTP0581029 son de 50.000-80.000 millones y la del 22-abr-25 es 80.000.000.000: faltan tres ceros.
CORRECCIONES_MONTO = {
    (date(2025, 4, 15), "BTP0581029"): (Decimal("80000000"), Decimal("80000000000")),
}


def _fecha(texto):
    """'07-ene-25' -> date(2025, 1, 7); acepta 'sept'."""
    coincidencia = PATRON_FECHA.match(texto.strip().lower())
    if not coincidencia:
        raise ValueError(f"Fecha no reconocida: {texto!r}")
    dia, mes, anio = coincidencia.groups()
    if mes not in MESES:
        raise ValueError(f"Mes no reconocido en la fecha {texto!r}")
    return date(2000 + int(anio), MESES[mes], int(dia))


def _monto(texto):
    """'1.600.000.000' -> Decimal('1600000000'). Puntos = separador de miles; la tabla no trae decimales."""
    limpio = texto.strip().replace(".", "")
    if not limpio.isdigit():
        raise ValueError(f"Monto no reconocido: {texto!r}")
    return Decimal(limpio)


def _clasificar(bono, nemo, vencimiento):
    """-> (tipo, moneda, nemotecnico, cupon). tipo: 'letra', 'btp', 'btu' o 'global'."""
    if PATRON_LOCAL.match(nemo):
        cupon = Decimal(int(nemo[3:6])) / 10
        if bono.lower().startswith("letra"):
            return "letra", "clp", nemo, cupon
        return nemo[:3].lower(), "clp" if nemo.startswith("BTP") else "uf", nemo, cupon

    if nemo.lower() not in SIN_NEMO:
        raise ValueError(f"Nemotécnico no reconocido: {nemo!r} ({bono!r})")
    externo = PATRON_GLOBAL.match(bono.strip())
    if not externo:
        raise ValueError(f"Bono externo no reconocido: {bono!r}")
    moneda, cupon_texto, anio = externo.groups()
    if int(anio) != vencimiento.year:
        raise ValueError(f"El año del nombre {bono!r} no calza con el vencimiento {vencimiento}")
    cupon = Decimal(cupon_texto.replace(",", "."))
    return "global", moneda.lower(), f"CHI {cupon.normalize():f} {vencimiento:%d/%m/%y}", cupon


def leer_archivo(ruta):
    """CSV 'Resumen colocaciones <año>' -> lista de dicts (una fila por bono y licitación)."""
    texto = ruta.read_text(encoding="utf-8-sig").replace('"', "")
    registros = []
    for numero, linea in enumerate(texto.splitlines(), start=1):
        partes = [p.strip() for p in linea.split(";")]
        if len(partes) != 6 or not PATRON_FECHA.match(partes[0].lower()):
            continue  # título, encabezado o línea vacía
        fecha_texto, bono, nemo, isin, venc_texto, monto_texto = partes
        fecha = _fecha(fecha_texto)
        vencimiento = _fecha(venc_texto)
        tipo, moneda, nemotecnico, cupon = _clasificar(bono, nemo, vencimiento)
        monto = _monto(monto_texto)

        correccion = CORRECCIONES_MONTO.get((fecha, nemotecnico))
        if correccion:
            if monto != correccion[0]:
                raise ValueError(f"Corrección de {nemotecnico} al {fecha}: se esperaba {correccion[0]}, viene {monto}")
            logger.info("Monto corregido: %s %s %s -> %s", fecha, nemotecnico, monto, correccion[1])
            monto = correccion[1]

        registros.append({
            "fecha_colocacion": fecha,
            "nemotecnico": nemotecnico,
            "instrumento": bono,
            "isin": isin if isin.lower() not in SIN_NEMO else None,
            "tipo": tipo,
            "moneda": moneda,
            "cupon": cupon,
            "vencimiento": vencimiento,
            "monto": monto,
            "es_reapertura": "(R)" in bono,
            "linea_origen": f"{ruta.name}:{numero}",
        })
    if not registros:
        raise ValueError(f"No se leyó ninguna colocación de {ruta.name}")
    return registros


def _validar(registros):
    """Controles: claves repetidas, licitaciones en fin de semana y vencimientos anteriores a la colocación."""
    claves = [(r["fecha_colocacion"], r["nemotecnico"]) for r in registros]
    repetidas = {c for c in claves if claves.count(c) > 1}
    if repetidas:
        raise ValueError(f"Colocaciones repetidas (fecha, bono): {sorted(repetidas)}")
    for r in registros:
        if r["fecha_colocacion"].weekday() >= 5:
            logger.warning("Licitación en fin de semana (¿error de tipeo en la fecha?): %s %s [%s]",
                           r["fecha_colocacion"], r["nemotecnico"], r["linea_origen"])
        if r["vencimiento"] <= r["fecha_colocacion"]:
            raise ValueError(f"Vence antes de colocarse: {r}")


def transformar(rutas):
    """Los CSV de colocaciones -> lista única de registros, validada."""
    registros = []
    for ruta in rutas:
        registros.extend(leer_archivo(ruta))
    _validar(registros)
    for r in registros:
        del r["linea_origen"]
    return registros