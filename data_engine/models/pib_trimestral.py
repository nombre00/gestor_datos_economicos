from django.db import models

from data_engine.models.cuenta_nacional_gasto import MedidaCuentaNacional


class PibTrimestralQuerySet(models.QuerySet):
    def serie(self, medida=MedidaCuentaNacional.REAL, desestacionalizado=False):
        """Serie trimestral del PIB en una medida, ordenada por fecha.
        - NOMINAL: solo existe sin desestacionalizar.
        - REAL: existe original y desestacionalizada."""
        return (
            self.filter(medida=medida, desestacionalizado=desestacionalizado)
            .order_by("fecha")
            .values("fecha", "anio", "trimestre", "valor")
        )


class PibTrimestral(models.Model):
    """PIB trimestral del Banco Central (BDE, cuentas nacionales, series empalmadas referencia 2018),
    desde 1996. Tabla larga: una fila por trimestre y serie. Valores en miles de millones de pesos.
    Tres series:
    - nominal (precios corrientes), original;
    - real (volumen a precios del año anterior encadenado), original;
    - real desestacionalizada (sale de agregar el IMACEC desestacionalizado).
    OJO: las series reales encadenadas no son aditivas entre componentes, pero sí se pueden sumar
    los 4 trimestres de una misma serie para aproximar el año."""

    fecha = models.DateField()                          # primer día del trimestre: 2024-04-01 = II.2024
    anio = models.PositiveSmallIntegerField()
    trimestre = models.PositiveSmallIntegerField()      # 1 a 4
    codigo = models.CharField(max_length=40)            # código BCCh: F032.PIB.FLU.R.CLP.EP18.Z.Z.1.T
    medida = models.CharField(max_length=10, choices=MedidaCuentaNacional.choices)
    desestacionalizado = models.BooleanField(default=False)
    nombre = models.CharField(max_length=150)
    valor = models.DecimalField(max_digits=20, decimal_places=6)

    fuente = models.CharField(max_length=100, default="bcch_ccnn_pib_trimestral")
    fecha_carga = models.DateTimeField(auto_now_add=True)

    objects = PibTrimestralQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["fecha", "codigo"], name="uniq_pib_trimestral")
        ]
        indexes = [
            models.Index(fields=["medida", "desestacionalizado"]),
            models.Index(fields=["fecha"]),
        ]

    def __str__(self):
        ajuste = " desest." if self.desestacionalizado else ""
        return f"{self.anio}-T{self.trimestre} | {self.medida}{ajuste}: {self.valor}"