"""
bono_tesoreria_movimiento.py (modelo)

Movimientos de los bonos de Tesorería (BTP, BTU y bonos externos CHI), 2014-2024: emisiones y amortizaciones,
incluidas las recompras e intercambios (canjes). Fuente: DIPRES, respuesta a la solicitud de transparencia
SAIP 4194 (hoja "Detalle").

Notas de diseño:
- Tabla larga: una fila por bono, fecha y tipo de movimiento. Solo se guardan los movimientos distintos de cero.
- Los montos se guardan TAL COMO VIENEN en la fuente, en unidades (no millones):
  - monto_nominal: en la moneda de denominación del bono (pesos, UF, dólares o euros).
  - monto_liquidacion: valor presente (lo que efectivamente entró o salió de caja), en la moneda de
    liquidación: pesos para BTP y BTU, dólares para los CHI (aunque estén denominados en euros o pesos).
    La amortización regular no tiene valor de liquidación en la fuente (queda vacío).
- La diferencia entre monto_nominal y monto_liquidacion (llevados a la misma moneda) es la diferencia
  carátula vs caja que explica parte del residuo del notebook 002.
"""

from django.db import models


class MonedaBono(models.TextChoices):
    CLP = "clp", "Pesos"
    UF = "uf", "Unidades de Fomento"
    USD = "usd", "Dólares"
    EUR = "eur", "Euros"


class TipoMovimientoBono(models.TextChoices):
    EMISION_CAJA = "emision_caja", "Emisión con recaudación en caja"
    EMISION_INTERCAMBIO = "emision_intercambio", "Emisión entregada a cambio de otros bonos"
    EMISION_RECOMPRA = "emision_recompra", "Emisión para financiar una recompra"
    AMORTIZACION_REGULAR = "amortizacion_regular", "Pago del capital al vencimiento"
    AMORTIZACION_RECOMPRA = "amortizacion_recompra", "Bono prepagado (recomprado) con caja"
    AMORTIZACION_INTERCAMBIO = "amortizacion_intercambio", "Bono retirado a cambio de nuevas emisiones"


TIPOS_EMISION = [
    TipoMovimientoBono.EMISION_CAJA,
    TipoMovimientoBono.EMISION_INTERCAMBIO,
    TipoMovimientoBono.EMISION_RECOMPRA,
]
TIPOS_GESTION = [   # operaciones de gestión de deuda (no son colocaciones ni pagos normales)
    TipoMovimientoBono.EMISION_INTERCAMBIO,
    TipoMovimientoBono.EMISION_RECOMPRA,
    TipoMovimientoBono.AMORTIZACION_RECOMPRA,
    TipoMovimientoBono.AMORTIZACION_INTERCAMBIO,
]


class BonoTesoreriaMovimientoQuerySet(models.QuerySet):
    def gestion(self):
        """Solo recompras e intercambios (y las emisiones que los financian)."""
        return self.filter(tipo_movimiento__in=TIPOS_GESTION)

    def por_anio_y_tipo(self):
        """Montos nominales y de liquidación sumados por año, moneda y tipo de movimiento."""
        return (
            self.values("anio", "moneda", "moneda_liquidacion", "tipo_movimiento")
            .annotate(nominal=models.Sum("monto_nominal"), liquidacion=models.Sum("monto_liquidacion"))
            .order_by("anio", "moneda", "tipo_movimiento")
        )


class BonoTesoreriaMovimiento(models.Model):
    nemotecnico = models.CharField(max_length=20)                 # BTP0600143, BTU0300124, CHI...
    moneda = models.CharField(max_length=3, choices=MonedaBono.choices)
    anio_vencimiento = models.PositiveSmallIntegerField()
    fecha = models.DateField()                                   # fecha de ejecución del movimiento
    anio = models.PositiveSmallIntegerField()
    tipo_movimiento = models.CharField(max_length=30, choices=TipoMovimientoBono.choices)
    monto_nominal = models.DecimalField(max_digits=20, decimal_places=2)
    monto_liquidacion = models.DecimalField(max_digits=20, decimal_places=2, null=True, blank=True)
    moneda_liquidacion = models.CharField(max_length=3, choices=MonedaBono.choices)

    fuente = models.CharField(max_length=50, default="dipres_saip_4194")
    fecha_carga = models.DateTimeField(auto_now_add=True)

    objects = BonoTesoreriaMovimientoQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["nemotecnico", "fecha", "tipo_movimiento"],
                name="uniq_bono_tesoreria_movimiento",
            )
        ]
        indexes = [
            models.Index(fields=["anio", "tipo_movimiento"]),
            models.Index(fields=["nemotecnico"]),
        ]

    @property
    def es_emision(self):
        return self.tipo_movimiento in TIPOS_EMISION

    def __str__(self):
        return f"{self.fecha} | {self.nemotecnico} | {self.get_tipo_movimiento_display()}: {self.monto_nominal}"