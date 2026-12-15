import logging
from pathlib import Path

from django.conf import settings

from data_engine.repositories.pib_trimestral import guardar
from data_engine.services.transform.pib_trimestral import transformar

logger = logging.getLogger(__name__)

PATRON_ARCHIVOS = "BCCh PIB trimestral*.xlsx"


def ingerir(carpeta=None):
    carpeta = Path(carpeta) if carpeta else Path(settings.BASE_DIR).parent / "datasets" / "raw"
    rutas = sorted(carpeta.glob(PATRON_ARCHIVOS))
    if not rutas:
        raise FileNotFoundError(f"No hay archivos '{PATRON_ARCHIVOS}' en {carpeta}")

    logger.info("Archivos: %s", [r.name for r in rutas])
    registros = transformar(rutas)
    resumen = guardar(registros)
    logger.info("PIB trimestral (BCCh): %s", resumen)
    return resumen