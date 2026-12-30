"""Motor de deuda v1 (notebook 006, parte 2): simula año a año la cartera de bonos de Tesorería sobre muchos caminos.

En cada año t y en cada camino:
    intereses_t     = cupones de los bonos vivos al inicio del año (tasa_costo × nominal × tipo de cambio del año)
    amortizaciones_t = capital de los bonos que vencen en el año
    necesidades_t   = déficit primario_t + intereses_t + amortizaciones_t − uso de activos_t   (clase 2.8)
    emisión_t       = necesidades_t, repartida entre instrumentos según la estrategia, a la tasa simulada del año
    deuda_t         = bonos vivos al cierre del año, valorizados al tipo de cambio / UF del año

Convención de tiempos (simplificación de la v1): todos los flujos ocurren al CIERRE del año. Los bonos vivos al
inicio del año pagan un año completo de cupón (también los que vencen ese año); el capital se paga al cierre; los
bonos nuevos se colocan al cierre y pagan cupón desde el año siguiente. Así no hay circularidad entre intereses y
emisión. Los BTU pagan cupón real (tasa × nominal en UF × UF del año); el reajuste de la UF NO es interés: sube el
stock en pesos (efecto valoración, igual que en la DIPRES y en el notebook 002).

Identidad que debe cumplirse (prueba en tests/test_modeling.py): con tipos de cambio constantes,
    deuda_t − deuda_(t−1) = déficit primario_t + intereses_t − uso de activos_t.

No depende de Django: recibe la cartera (de modeling/cartera.py) y matrices (años × caminos) ya simuladas.
"""
import numpy as np
import pandas as pd

# Estrategia de emisión: (instrumento, moneda, plazo en años, proporción de la emisión). Las proporciones suman 1.
# El nombre del instrumento es la clave de `tasas_nuevas`.
ESTRATEGIA_EJEMPLO = (
    ("BTP 10", "clp", 10, 0.30),
    ("BTU 10", "uf", 10, 0.30),
    ("USD 10", "usd", 10, 0.15),
    ("EUR 10", "eur", 10, 0.25),
)
PERCENTILES = (5, 25, 50, 75, 95)


def a_anual(matriz, fechas, anios, metodo="promedio"):
    """Matriz mensual (meses × caminos) -> matriz anual (años × caminos).
    metodo="promedio": promedio de los meses de cada año (para tasas: la tasa típica a la que se coloca en el año).
    metodo="cierre": último mes de cada año (para tipos de cambio y UF: la valorización al 31 de diciembre).
    Falla si algún año pedido no está completo en la simulación."""
    fechas = pd.DatetimeIndex(fechas)
    filas = []
    for anio in anios:
        en_anio = fechas.year == anio
        if en_anio.sum() != 12:
            raise ValueError(f"El año {anio} tiene {en_anio.sum()} meses simulados (se necesitan 12)")
        bloque = matriz[en_anio]
        filas.append(bloque.mean(axis=0) if metodo == "promedio" else bloque[-1])
    return np.vstack(filas)


def _por_anio(valor, n_anios, n_caminos, nombre):
    """Acepta un número, un vector por año (A,) o una matriz (A, N) y devuelve siempre (A, N)."""
    arreglo = np.asarray(valor, dtype=float)
    if arreglo.ndim == 0:
        return np.full((n_anios, n_caminos), float(arreglo))
    if arreglo.ndim == 1:
        if len(arreglo) != n_anios:
            raise ValueError(f"{nombre}: se esperaban {n_anios} años, vienen {len(arreglo)}")
        return np.repeat(arreglo[:, None], n_caminos, axis=1)
    if arreglo.shape != (n_anios, n_caminos):
        raise ValueError(f"{nombre}: forma {arreglo.shape}, se esperaba {(n_anios, n_caminos)}")
    return arreglo


def simular(cartera, anios, pib, tipos_cambio, tasas_nuevas, deficit_primario_pct, estrategia=ESTRATEGIA_EJEMPLO,
            uso_activos=0.0):
    """Corre el motor.
    - cartera: DataFrame con nemotecnico, moneda, vencimiento (date), nominal (unidades de la moneda) y tasa_costo (%).
      Debe ser la cartera vigente al inicio del primer año (cartera.vigentes_al + cartera.con_tasa_costo).
    - anios: años simulados, consecutivos (ej. range(2027, 2037)).
    - pib: PIB nominal en pesos, (A, N).
    - tipos_cambio: dict moneda -> pesos por unidad al cierre de cada año, (A, N) o (A,). Debe traer todas las
      monedas de la cartera y de la estrategia salvo "clp" (uf, usd, eur, chf...).
    - tasas_nuevas: dict instrumento -> tasa de colocación (%) de cada año, (A, N) o (A,).
    - deficit_primario_pct: déficit primario en % del PIB (positivo = déficit), número, (A,) o (A, N).
    - uso_activos: pesos que se sacan de los fondos (FEES, caja) para financiar el año; número, (A,) o (A, N).
    Devuelve un dict de matrices (A, N) en pesos: intereses, amortizaciones, deficit_primario, necesidades,
    emision, deuda; y en % del PIB: intereses_pib, deuda_pib, necesidades_pib. Más "emision_por_instrumento"
    (dict instrumento -> (A, N) en pesos)."""
    anios = list(anios)
    if anios != list(range(anios[0], anios[0] + len(anios))):
        raise ValueError("Los años deben ser consecutivos")
    pib = np.asarray(pib, dtype=float)
    n_anios, n_caminos = pib.shape
    if n_anios != len(anios):
        raise ValueError(f"pib tiene {n_anios} años y se pidieron {len(anios)}")
    if abs(sum(p for *_, p in estrategia) - 1) > 1e-9:
        raise ValueError("Las proporciones de la estrategia deben sumar 1")

    tc = {"clp": np.ones((n_anios, n_caminos))}
    tc.update({m: _por_anio(v, n_anios, n_caminos, f"tipo de cambio {m}") for m, v in tipos_cambio.items()})
    monedas = set(cartera["moneda"]) | {m for _, m, _, _ in estrategia}
    faltan = sorted(monedas - set(tc))
    if faltan:
        raise ValueError(f"Falta el tipo de cambio de: {faltan}")
    tasas = {i: _por_anio(v, n_anios, n_caminos, f"tasa {i}") for i, v in tasas_nuevas.items()}
    faltan = sorted({i for i, *_ in estrategia} - set(tasas))
    if faltan:
        raise ValueError(f"Falta la tasa de colocación de: {faltan}")
    deficit = _por_anio(deficit_primario_pct, n_anios, n_caminos, "déficit primario") / 100 * pib
    activos = _por_anio(uso_activos, n_anios, n_caminos, "uso de activos")

    # Cartera inicial: se agrupa por moneda y año de vencimiento (nominal y cupón anual en la moneda).
    inicial = cartera.assign(anio_venc=pd.to_datetime(cartera["vencimiento"]).dt.year)
    if (inicial["anio_venc"] < anios[0]).any():
        raise ValueError(f"La cartera trae bonos que vencen antes de {anios[0]}: usar cartera.vigentes_al")
    inicial["cupon_anual"] = inicial["nominal"] * inicial["tasa_costo"] / 100
    inicial = inicial.groupby(["moneda", "anio_venc"], as_index=False)[["nominal", "cupon_anual"]].sum()

    # Cohortes de bonos nuevos: una por año e instrumento, con monto y tasa distintos en cada camino.
    cohortes = []   # dicts: moneda, vence (año), monto (N,), cupon (N,)

    salida = {k: np.zeros((n_anios, n_caminos)) for k in ["intereses", "amortizaciones", "necesidades", "emision", "deuda"]}
    emision_por_instrumento = {i: np.zeros((n_anios, n_caminos)) for i, *_ in estrategia}

    for k, anio in enumerate(anios):
        intereses = np.zeros(n_caminos)
        amortizaciones = np.zeros(n_caminos)
        for fila in inicial.itertuples():
            factor = tc[fila.moneda][k]
            intereses += fila.cupon_anual * factor
            if fila.anio_venc == anio:
                amortizaciones += fila.nominal * factor
        for c in cohortes:
            if c["vence"] >= anio:
                factor = tc[c["moneda"]][k]
                intereses += c["cupon"] * factor
                if c["vence"] == anio:
                    amortizaciones += c["monto"] * factor
        # Se descartan los bonos que ya vencieron (para que el bucle no crezca sin necesidad).
        inicial = inicial[inicial["anio_venc"] > anio]
        cohortes = [c for c in cohortes if c["vence"] > anio]

        necesidades = deficit[k] + intereses + amortizaciones - activos[k]
        for instrumento, moneda, plazo, proporcion in estrategia:
            pesos = necesidades * proporcion
            monto = pesos / tc[moneda][k]                       # en unidades de la moneda
            cohortes.append({"moneda": moneda, "vence": anio + plazo, "monto": monto,
                             "cupon": monto * tasas[instrumento][k] / 100})
            emision_por_instrumento[instrumento][k] = pesos

        deuda = np.zeros(n_caminos)
        for fila in inicial.itertuples():
            deuda += fila.nominal * tc[fila.moneda][k]
        for c in cohortes:
            deuda += c["monto"] * tc[c["moneda"]][k]

        salida["intereses"][k] = intereses
        salida["amortizaciones"][k] = amortizaciones
        salida["necesidades"][k] = necesidades
        salida["emision"][k] = necesidades
        salida["deuda"][k] = deuda

    salida["deficit_primario"] = deficit
    for nombre in ["intereses", "deuda", "necesidades"]:
        salida[f"{nombre}_pib"] = 100 * salida[nombre] / pib
    salida["emision_por_instrumento"] = emision_por_instrumento
    return salida


def resumen_percentiles(matriz, anios, percentiles=PERCENTILES):
    """Matriz (años × caminos) -> tabla con un percentil por columna y un año por fila."""
    return pd.DataFrame(np.percentile(matriz, percentiles, axis=1).T, index=list(anios),
                        columns=[f"p{p}" for p in percentiles])


def costo_en_riesgo(matriz, anios, nivel=95):
    """Costo en Riesgo (Cost-at-Risk) por año: cuánto más alto puede ser el costo que en el caso típico.
    CaR = percentil `nivel` − mediana. Se aplica a intereses (en pesos o en % del PIB)."""
    tabla = resumen_percentiles(matriz, anios, (50, nivel))
    tabla["costo_en_riesgo"] = tabla[f"p{nivel}"] - tabla["p50"]
    return tabla