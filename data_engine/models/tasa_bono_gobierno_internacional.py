from django.db import models


class TasaBonoGobiernoInternacionalQuerySet(models.QuerySet):
    def serie(self, pais):
        """Serie mensual de la tasa a 10 años de un país (código ISO: "USA", "EUR", "BRA"...), ordenada por fecha."""
        return self.filter(pais=pais).order_by("fecha").values("fecha", "valor")


class TasaBonoGobiernoInternacional(models.Model):
    """Tasas de bonos de gobierno a 10 años de otros países, mensuales, en % anual.
    Fuente: BDE del Banco Central, que las toma de la OCDE ("Bonos de gobierno a diez años").
    - USA: el Treasury a 10 años (desde 1953), base de los bonos chilenos en dólares.
    - EUR: zona euro (desde 1970). Es un promedio de la región según la OCDE, no el Bund alemán:
      queda sobre el Bund cuando los países del sur pagan más (por ejemplo, 2010-2012).
    - Otros países (Brasil, Colombia, Polonia, República Checa, Corea, Japón, Reino Unido) para comparar.
    La fila de Chile del cuadro (BCP a 10 años) NO se guarda aquí: ya está en TasaInteresMercado."""

    fecha = models.DateField()                  # primer día del mes
    codigo = models.CharField(max_length=40)    # código BCCh: F019.TBG.TAS.10.M
    pais = models.CharField(max_length=3)       # ISO 3166 alfa-3; "EUR" = zona euro
    nombre_pais = models.CharField(max_length=40)
    plazo_anios = models.PositiveSmallIntegerField(default=10)
    valor = models.DecimalField(max_digits=10, decimal_places=6)

    fuente = models.CharField(max_length=100, default="bcch_bde_ocde_bonos_10")
    fecha_carga = models.DateTimeField(auto_now_add=True)

    objects = TasaBonoGobiernoInternacionalQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["fecha", "codigo"], name="uniq_tasa_bono_gobierno_internacional")
        ]
        indexes = [
            models.Index(fields=["pais", "fecha"]),
        ]

    def __str__(self):
        return f"{self.fecha:%Y-%m} | {self.nombre_pais} 10 años: {self.valor}"