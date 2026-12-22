from django.db import models


class SpreadSoberanoQuerySet(models.QuerySet):
    def serie(self, pais):
        """Serie diaria del spread de un país ("CHL", "PER", "LAT" = América Latina...), ordenada por fecha."""
        return self.filter(pais=pais).order_by("fecha").values("fecha", "valor_pb")


class SpreadSoberano(models.Model):
    """Spread soberano EMBIG (JP Morgan) por país, DIARIO, en puntos básicos (100 pb = 1%).
    Es lo que rinden los bonos en dólares del país por sobre el Tesoro de EE.UU. de plazo similar.
    Fuente: BCRPData (Banco Central de Reserva del Perú), que redistribuye el índice de JP Morgan;
    el Banco Central de Chile no lo publica en su BDE. Las series de Chile, Perú y América Latina
    parten el 04-01-2016. Una fila por día hábil y serie; los días sin dato ("n.d.") no se guardan.
    Para modelar se pasa a mensual (promedio del mes), igual que las demás tasas."""

    fecha = models.DateField()
    codigo = models.CharField(max_length=20)       # código BCRP: PD43671XD
    pais = models.CharField(max_length=3)          # ISO 3166 alfa-3; "LAT" = EMBIG América Latina
    nombre = models.CharField(max_length=60)       # "EMBIG Chile"
    valor_pb = models.DecimalField(max_digits=10, decimal_places=4)

    fuente = models.CharField(max_length=100, default="bcrp_embig_diario")
    fecha_carga = models.DateTimeField(auto_now_add=True)

    objects = SpreadSoberanoQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["fecha", "codigo"], name="uniq_spread_soberano")
        ]
        indexes = [
            models.Index(fields=["pais", "fecha"]),
        ]

    def __str__(self):
        return f"{self.fecha} | {self.nombre}: {self.valor_pb} pb"