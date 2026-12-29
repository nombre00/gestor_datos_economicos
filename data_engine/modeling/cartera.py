"""Cartera de bonos de Tesorería para el motor de deuda (notebook 006_motor_deuda).

Una "cartera" es un DataFrame con una fila por bono vigente:
    nemotecnico | moneda (clp, uf, usd, eur, chf) | vencimiento (date) | cupon (% anual) | nominal (unidades de la moneda)

Base: stock por bono de la DIPRES (respuesta SAIP 4194) al cierre de un año, más las colocaciones posteriores
que informa Hacienda, menos los bonos que vencieron. Desde 2025 las colocaciones salen del dataset 14
(ColocacionTesoreria, "Resumen colocaciones <año>"), que trae cada licitación con sus reaperturas. El cupón y la fecha de vencimiento se leen del nemotécnico:
- BTP / BTU: "BTP" o "BTU" + cupón en décimas de punto (3 dígitos) + mes (2) + año (2) de vencimiento.
  Ej.: BTP0600433 = 6,0% con vencimiento en abril de 2033; BTP0231028 = 2,3% en octubre de 2028;
  BTU0300130 = 3,0% en enero de 2030. Cupón 000 = bono cupón cero (BTP0000527 = mayo de 2027): su costo está
  en el descuento, no en el cupón, y se estima con tasa_cupon_cero.
- CHI (bonos globales): "CHI <cupón> <dd/mm/aa>", con el cupón en decimales o fracciones.
  Ej.: "CHI 3 7/8 05/08/20" = 3,875% al 05-08-2020; "CHI 0.1 26/01/27" = 0,10% al 26-01-2027.
No depende de Django: recibe datos ya cargados (listas de dicts o DataFrames).
"""
import re
from datetime import date
from fractions import Fraction

import pandas as pd

COLUMNAS = ["nemotecnico", "moneda", "vencimiento", "cupon", "nominal"]
PATRON_LOCAL = re.compile(r"^(BTP|BTU)(\d{3})(\d{2})(\d{2})$")
PATRON_GLOBAL = re.compile(r"^CHI\s+(.+?)\s+(\d{2})/(\d{2})/(\d{2})$")


def _cupon_texto(texto):
    """'3 7/8' -> 3.875; '0.555' -> 0.555; '4' -> 4.0; '5 1/2' -> 5.5."""
    total = Fraction(0)
    for parte in texto.split():
        total += Fraction(parte)
    return float(total)


def parsear_nemotecnico(nemotecnico):
    """Nemotécnico DIPRES -> (cupón en % anual, fecha de vencimiento).
    Para BTP/BTU la fuente no trae el día: se usa el día 1 del mes de vencimiento."""
    texto = nemotecnico.strip()
    local = PATRON_LOCAL.match(texto)
    if local:
        _, cupon, mes, anio = local.groups()
        return int(cupon) / 10, date(2000 + int(anio), int(mes), 1)
    externo = PATRON_GLOBAL.match(texto)
    if externo:
        cupon, dia, mes, anio = externo.groups()
        return _cupon_texto(cupon), date(2000 + int(anio), int(mes), int(dia))
    raise ValueError(f"Nemotécnico no reconocido: {nemotecnico!r}")


def nemotecnico_local(tipo, cupon, vencimiento):
    """Arma el nemotécnico de un BTP/BTU de Hacienda: ('btp', 6.0, date(2033, 4, 1)) -> 'BTP0600433'.
    El cupón va en décimas de punto (3 dígitos), como en los nemotécnicos de la DIPRES."""
    return f"{tipo.upper()}{round(cupon * 10):03d}{vencimiento.month:02d}{vencimiento.year % 100:02d}"


def cartera_dipres(stocks, anio):
    """Stocks DIPRES (filas con nemotecnico, moneda, anio, stock_final) -> cartera al cierre de `anio`.
    Solo bonos con stock final positivo."""
    df = pd.DataFrame(stocks)
    df = df[(df["anio"] == anio) & (df["stock_final"].astype(float) > 0)].copy()
    cupones = df["nemotecnico"].map(parsear_nemotecnico)
    df["cupon"] = [c for c, _ in cupones]
    df["vencimiento"] = [v for _, v in cupones]
    df["nominal"] = df["stock_final"].astype(float)
    df["moneda"] = df["moneda"].str.lower()
    return df[COLUMNAS].reset_index(drop=True)


def colocaciones_locales(bonos_locales, desde, hasta):
    """Colocaciones de BTP y BTU de Hacienda entre `desde` y `hasta` (fechas de emisión, inclusive) -> filas de cartera.
    Montos: BTP en millones de pesos, BTU en miles de UF (convención de BonoLocal); se usa el colocado si existe.
    Se excluyen las Letras (cupón cero de corto plazo)."""
    filas = []
    for b in bonos_locales:
        if b["tipo_instrumento"] not in ("btp", "btu") or not (desde <= b["fecha_emision"] <= hasta):
            continue
        monto = b["monto_colocado"] if b["monto_colocado"] is not None else b["monto_emitido"]
        if monto is None:
            continue
        escala, moneda = (1e6, "clp") if b["tipo_instrumento"] == "btp" else (1e3, "uf")
        cupon = float(b["tasa_caratula"])
        vencimiento = b["fecha_vencimiento"]
        filas.append({
            "nemotecnico": nemotecnico_local(b["tipo_instrumento"], cupon, vencimiento),
            "moneda": moneda,
            "vencimiento": date(vencimiento.year, vencimiento.month, 1),
            "cupon": cupon,
            "nominal": float(monto) * escala,
        })
    return pd.DataFrame(filas, columns=COLUMNAS)


def colocaciones_externas(bonos_externos, desde, hasta):
    """Colocaciones de bonos globales de Hacienda entre `desde` y `hasta` -> filas de cartera.
    Monto en millones de la moneda (convención de BonoExterno). Bonos de tasa variable (sin cupón fijo) se excluyen."""
    filas = []
    for b in bonos_externos:
        if not (desde <= b["fecha_emision"] <= hasta) or b["tasa_caratula_fija"] is None:
            continue
        cupon = float(b["tasa_caratula_fija"])
        vencimiento = b["fecha_vencimiento"]
        filas.append({
            "nemotecnico": f"CHI {cupon:g} {vencimiento:%d/%m/%y}",
            "moneda": b["moneda"],
            "vencimiento": vencimiento,
            "cupon": cupon,
            "nominal": float(b["monto"]) * 1e6,
        })
    return pd.DataFrame(filas, columns=COLUMNAS)


def colocaciones_tesoreria(colocaciones, desde, hasta, incluir_letras=True):
    """Colocaciones del dataset 14 (ColocacionTesoreria) entre `desde` y `hasta` (fechas de licitación, inclusive)
    -> filas de cartera. Trae locales y globales, con todas las reaperturas; el monto ya viene en unidades.
    Para BTP, BTU y Letras el vencimiento se lleva al día 1 del mes, igual que parsear_nemotecnico, para que
    una reapertura se sume al mismo bono de la cartera DIPRES en consolidar. Los globales mantienen su fecha.
    Las Letras (cupón cero de corto plazo) son deuda mientras están vigentes; vigentes_al las saca al vencer."""
    filas = []
    for c in colocaciones:
        if not (desde <= c["fecha_colocacion"] <= hasta):
            continue
        if c["tipo"] == "letra" and not incluir_letras:
            continue
        vencimiento = c["vencimiento"]
        if c["tipo"] != "global":
            vencimiento = date(vencimiento.year, vencimiento.month, 1)
        filas.append({
            "nemotecnico": c["nemotecnico"],
            "moneda": c["moneda"],
            "vencimiento": vencimiento,
            "cupon": float(c["cupon"]),
            "nominal": float(c["monto"]),
        })
    return pd.DataFrame(filas, columns=COLUMNAS)


def consolidar(*carteras):
    """Une carteras y suma el nominal de un mismo bono (las reaperturas se suman al bono original)."""
    df = pd.concat([c for c in carteras if len(c)], ignore_index=True)
    return (
        df.groupby(["nemotecnico", "moneda", "vencimiento", "cupon"], as_index=False)["nominal"].sum()
        .sort_values(["vencimiento", "moneda"]).reset_index(drop=True)[COLUMNAS]
    )


def tasa_cupon_cero(movimientos, uf_diaria=None):
    """Tasa implícita de colocación (% anual) de los bonos cupón cero (cupón 000), desde los movimientos DIPRES.
    Un cupón cero se vende bajo par: se recibe VP hoy y se devuelve el nominal al vencimiento, así que
        tasa = (nominal / VP) ^ (1 / años al vencimiento) − 1.
    Se usan las emisiones con valor de liquidación (caja, recompra e intercambio) y se promedia por bono,
    ponderando por nominal. Para BTU el VP viene en pesos: se pasa a UF con la UF del día (`uf_diaria`: Serie
    indexada por fecha), y la tasa resultante es REAL. Para BTP es nominal.
    Devuelve un dict nemotecnico -> tasa (%)."""
    df = pd.DataFrame(movimientos)
    df = df[df["tipo_movimiento"].str.startswith("emision") & df["monto_liquidacion"].notna()].copy()
    df = df[df["nemotecnico"].str.match(r"^BT[PU]000")]
    if df.empty:
        return {}
    df["nominal"] = df["monto_nominal"].astype(float)
    df["vp"] = df["monto_liquidacion"].astype(float)
    es_uf = df["moneda"].str.lower() == "uf"
    if es_uf.any():
        if uf_diaria is None:
            raise ValueError("Hay bonos cupón cero en UF: falta uf_diaria para pasar el VP de pesos a UF")
        uf = uf_diaria.sort_index()
        df.loc[es_uf, "vp"] = df.loc[es_uf].apply(lambda f: f["vp"] / uf.asof(pd.Timestamp(f["fecha"])), axis=1)
    vencimientos = df["nemotecnico"].map(lambda n: parsear_nemotecnico(n)[1])
    anios = (pd.to_datetime(vencimientos) - pd.to_datetime(df["fecha"])).dt.days / 365.25
    df["tasa"] = 100 * ((df["nominal"] / df["vp"]) ** (1 / anios) - 1)
    df["peso"] = df["nominal"]
    return (
        df.groupby("nemotecnico").apply(lambda g: (g["tasa"] * g["peso"]).sum() / g["peso"].sum(), include_groups=False)
        .to_dict()
    )


def con_tasa_costo(cartera, tasas_cupon_cero, tasa_respaldo=None):
    """Agrega la columna tasa_costo (% anual): el cupón, salvo en los cupón cero, donde va su tasa implícita.
    Si falta la tasa de algún cupón cero (ej. colocado por Hacienda después de 2024, sin valor presente en la DIPRES):
    - con `tasa_respaldo` (dict moneda -> % o un número), se usa ese valor y se informa qué bonos lo usaron;
    - sin respaldo, se lanza ValueError para no subestimar el costo en silencio."""
    df = cartera.copy()
    df["tasa_costo"] = df["cupon"]
    cero = df["cupon"] == 0
    faltan = df.loc[cero & ~df["nemotecnico"].isin(list(tasas_cupon_cero))]
    if len(faltan) and tasa_respaldo is None:
        raise ValueError(f"Sin tasa implícita para los cupón cero: {sorted(faltan['nemotecnico'])}")
    df.loc[cero, "tasa_costo"] = df.loc[cero, "nemotecnico"].map(tasas_cupon_cero)
    if len(faltan):
        respaldo = faltan["moneda"].map(tasa_respaldo) if isinstance(tasa_respaldo, dict) else tasa_respaldo
        df.loc[faltan.index, "tasa_costo"] = respaldo
        print(f"Cupón cero con tasa de respaldo: {sorted(faltan['nemotecnico'])}")
    if df["tasa_costo"].isna().any():
        raise ValueError(f"Bonos sin tasa de costo: {sorted(df.loc[df['tasa_costo'].isna(), 'nemotecnico'])}")
    return df


def vigentes_al(cartera, fecha):
    """Bonos que siguen vigentes en `fecha` (vencimiento posterior)."""
    return cartera[cartera["vencimiento"] > fecha].reset_index(drop=True)


def en_pesos(cartera, tipos_de_cambio):
    """Agrega columnas en pesos: nominal_clp e intereses_anuales_clp (tasa × nominal).
    Usa tasa_costo si existe (ver con_tasa_costo), si no el cupón. Para los BTU la tasa es real: el costo nominal
    en pesos además incluye el reajuste de la UF, que el motor agrega con la inflación simulada.
    `tipos_de_cambio`: dict moneda -> pesos por unidad (clp = 1, uf, usd, eur, chf)."""
    df = cartera.copy()
    factor = df["moneda"].map({**tipos_de_cambio, "clp": 1.0})
    if factor.isna().any():
        faltan = sorted(df.loc[factor.isna(), "moneda"].unique())
        raise ValueError(f"Falta el tipo de cambio de: {faltan}")
    df["nominal_clp"] = df["nominal"] * factor
    tasa = df["tasa_costo"] if "tasa_costo" in df else df["cupon"]
    df["intereses_anuales_clp"] = df["nominal_clp"] * tasa / 100
    return df