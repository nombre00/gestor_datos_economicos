"""
bono_tesoreria.py (ingestion)

Ingesta de la respuesta de la DIPRES a la solicitud SAIP 4194: movimientos (emisiones, amortizaciones,
recompras e intercambios) y stocks anuales de los bonos de Tesorería, 2014-2024.
Busca el Excel en datasets/raw/ (fuera de backend/) por patrón de nombre.

Uso:
    python manage.py shell -c "from data_engine.services.ingestion.bono_tesoreria import ingerir; print(ingerir())"
"""

import logging
from pathlib import Path

from django.conf import settings

from data_engine.repositories.bono_tesoreria import guardar
from data_engine.services.transform.bono_tesoreria import transformar

logger = logging.getLogger(__name__)

PATRON_ARCHIVO = "DIPRES SAIP 4194*.xlsx"


def ingerir(carpeta=None):
    carpeta = Path(carpeta) if carpeta else Path(settings.BASE_DIR).parent / "datasets" / "raw"
    rutas = sorted(carpeta.glob(PATRON_ARCHIVO))
    if not rutas:
        raise FileNotFoundError(f"No hay un archivo '{PATRON_ARCHIVO}' en {carpeta}")
    if len(rutas) > 1:
        raise ValueError(f"Hay más de un archivo '{PATRON_ARCHIVO}' en {carpeta}: {[r.name for r in rutas]}")

    logger.info("Archivo: %s", rutas[0].name)
    registros = transformar(rutas[0])
    resumen = guardar(registros)
    logger.info("Bonos de Tesorería (DIPRES SAIP 4194): %s", resumen)
    return resumen