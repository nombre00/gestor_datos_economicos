import logging
from decimal import Decimal

from django.db import transaction

from data_engine.models import ColocacionTesoreria

logger = logging.getLogger(__name__)

CAMPOS_A_COMPARAR = ["instrumento", "isin", "tipo", "moneda", "cupon", "vencimiento", "monto", "es_reapertura"]


def _normalizar(campo, valor):
    if campo in ("cupon", "monto") and valor is not None:
        return Decimal(valor).normalize()
    return valor


def guardar(registros):
    """Inserta o actualiza por (fecha_colocacion, nemotecnico). Hacienda corrige filas de la tabla del año en
    curso: cada cambio queda en el log como advertencia."""
    resumen = {"creados": 0, "actualizados": 0, "sin_cambios": 0}

    existentes = {(o.fecha_colocacion, o.nemotecnico): o for o in ColocacionTesoreria.objects.all()}

    nuevos, cambiados = [], []
    for r in registros:
        clave = (r["fecha_colocacion"], r["nemotecnico"])
        obj = existentes.get(clave)
        if obj is None:
            nuevos.append(ColocacionTesoreria(**r))
            continue

        diferencias = [
            campo for campo in CAMPOS_A_COMPARAR
            if _normalizar(campo, getattr(obj, campo)) != _normalizar(campo, r[campo])
        ]
        if diferencias:
            logger.warning(
                "Cambio detectado en %s: %s",
                clave,
                {c: (getattr(obj, c), r[c]) for c in diferencias},
            )
            for campo in diferencias:
                setattr(obj, campo, r[campo])
            cambiados.append(obj)
        else:
            resumen["sin_cambios"] += 1

    with transaction.atomic():
        ColocacionTesoreria.objects.bulk_create(nuevos, batch_size=1000)
        ColocacionTesoreria.objects.bulk_update(cambiados, CAMPOS_A_COMPARAR, batch_size=1000)

    resumen["creados"] = len(nuevos)
    resumen["actualizados"] = len(cambiados)
    return resumen