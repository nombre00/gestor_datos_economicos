from django.db import models


class TipoColocacion(models.TextChoices):
    LETRA = "letra", "Letra del Tesoro (cupón cero, menos de 1 año)"
    BTP = "btp", "Bono de Tesorería en Pesos"
    BTU = "btu", "Bono de Tesorería en UF"
    GLOBAL = "global", "Bono global (moneda extranjera)"


class ColocacionTesoreriaQuerySet(models.QuerySet):
    def entre(self, desde, hasta):
        """Colocaciones con fecha de licitación entre `desde` y `hasta` (inclusive), ordenadas por fecha."""
        return self.filter(fecha_colocacion__range=(desde, hasta)).order_by("fecha_colocacion", "nemotecnico")


class ColocacionTesoreria(models.Model):
    """Colocaciones de deuda de Tesorería por licitación (dataset 14), desde "Resumen colocaciones <año>" de
    Hacienda. Una fila por bono y fecha de licitación, INCLUIDAS las reaperturas (R), que BonoLocal no trae.
    `monto` va en UNIDADES de la moneda original: pesos (BTP y Letras), UF (BTU), dólares, euros o francos
    suizos (globales). Los globales no tienen nemotécnico local: se usa "CHI <cupón> <dd/mm/aa>", como en la
    cartera del motor de deuda (modeling/cartera.py)."""

    fecha_colocacion = models.DateField()
    nemotecnico = models.CharField(max_length=30)       # BTP0610456 o "CHI 3.375 14/04/32"
    instrumento = models.CharField(max_length=60)       # texto de Hacienda: "BTP-2056 (R)", "EUR 3,375 2032"
    isin = models.CharField(max_length=20, null=True, blank=True)
    tipo = models.CharField(max_length=10, choices=TipoColocacion.choices)
    moneda = models.CharField(max_length=3)             # clp, uf, usd, eur, chf
    cupon = models.DecimalField(max_digits=7, decimal_places=4)   # % anual; 0 = cupón cero
    vencimiento = models.DateField()
    monto = models.DecimalField(max_digits=20, decimal_places=2)
    es_reapertura = models.BooleanField(default=False)

    fuente = models.CharField(max_length=100, default="hacienda_resumen_colocaciones")
    fecha_carga = models.DateTimeField(auto_now_add=True)

    objects = ColocacionTesoreriaQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["fecha_colocacion", "nemotecnico"], name="uniq_colocacion_tesoreria")
        ]
        indexes = [
            models.Index(fields=["fecha_colocacion"]),
            models.Index(fields=["nemotecnico"]),
        ]

    def __str__(self):
        return f"{self.fecha_colocacion} | {self.nemotecnico}: {self.monto} {self.moneda}"