import logging
from pathlib import Path

from django.conf import settings

from data_engine.repositories.tasa_bono_gobierno_internacional import guardar
from data_engine.services.transform.tasa_bono_gobierno_internacional import transformar

logger = logging.getLogger(__name__)

PATRON_ARCHIVOS = "BCCh bonos gobierno 10 anios*.xlsx"


def ingerir(carpeta=None):
    carpeta = Path(carpeta) if carpeta else Path(settings.BASE_DIR).parent / "datasets" / "raw"
    rutas = sorted(carpeta.glob(PATRON_ARCHIVOS))
    if not rutas:
        raise FileNotFoundError(f"No hay archivos '{PATRON_ARCHIVOS}' en {carpeta}")

    logger.info("Archivos: %s", [r.name for r in rutas])
    registros = transformar(rutas)
    resumen = guardar(registros)
    logger.info("Bonos de gobierno a 10 años (BCCh/OCDE): %s", resumen)
    return resumen