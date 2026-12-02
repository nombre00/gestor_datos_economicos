"""
bono_tesoreria.py (repository)

Guarda los movimientos y stocks de bonos de Tesorería de forma idempotente: crea lo nuevo, actualiza lo que
cambió (avisando en el log) y no toca lo que está igual. Mismo patrón que los demás repositories, con una
función genérica porque el dataset tiene dos tablas gemelas en su forma de guardarse.
"""

import logging
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction

from data_engine.models import BonoTesoreriaMovimiento, BonoTesoreriaStock

logger = logging.getLogger(__name__)

DOS_DECIMALES = Decimal("0.01")
CAMPOS_DECIMALES = {"monto_nominal", "monto_liquidacion", "stock_inicial", "stock_final"}

TABLAS = {
    "movimientos": {
        "modelo": BonoTesoreriaMovimiento,
        "clave": ("nemotecnico", "fecha", "tipo_movimiento"),
        "comparar": ["moneda", "anio_vencimiento", "anio", "monto_nominal", "monto_liquidacion", "moneda_liquidacion"],
    },
    "stocks": {
        "modelo": BonoTesoreriaStock,
        "clave": ("nemotecnico", "anio"),
        "comparar": ["moneda", "anio_vencimiento", "stock_inicial", "stock_final"],
    },
}


def _normalizar(campo, valor):
    # Cuantizar SIEMPRE los Decimal antes de comparar, o aparecen falsos "cambio detectado"
    if campo in CAMPOS_DECIMALES and valor is not None:
        return Decimal(valor).quantize(DOS_DECIMALES, rounding=ROUND_HALF_UP)
    return valor


def _guardar_tabla(modelo, registros, campos_clave, campos_comparar):
    resumen = {"creados": 0, "actualizados": 0, "sin_cambios": 0}
    existentes = {tuple(getattr(o, c) for c in campos_clave): o for o in modelo.objects.all()}

    nuevos, cambiados = [], []
    for r in registros:
        clave = tuple(r[c] for c in campos_clave)
        obj = existentes.get(clave)
        if obj is None:
            nuevos.append(modelo(**r))
            continue

        diferencias = [
            campo for campo in campos_comparar
            if _normalizar(campo, getattr(obj, campo)) != _normalizar(campo, r[campo])
        ]
        if diferencias:
            logger.warning(
                "Cambio detectado en %s %s: %s",
                modelo.__name__, clave, {c: (getattr(obj, c), r[c]) for c in diferencias},
            )
            for campo in diferencias:
                setattr(obj, campo, r[campo])
            cambiados.append(obj)
        else:
            resumen["sin_cambios"] += 1

    modelo.objects.bulk_create(nuevos, batch_size=1000)
    modelo.objects.bulk_update(cambiados, campos_comparar, batch_size=1000)
    resumen["creados"] = len(nuevos)
    resumen["actualizados"] = len(cambiados)
    return resumen


def guardar(registros):
    """registros = {"movimientos": [...], "stocks": [...]} (salida de transform.bono_tesoreria.transformar).
    Guarda las dos tablas en una sola transacción: o se guardan ambas, o ninguna."""
    resumen = {}
    with transaction.atomic():
        for nombre, config in TABLAS.items():
            resumen[nombre] = _guardar_tabla(
                config["modelo"], registros[nombre], config["clave"], config["comparar"]
            )
    return resumen