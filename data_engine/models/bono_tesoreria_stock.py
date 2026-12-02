"""
bono_tesoreria_stock.py (modelo)

Stock nominal de cada bono de Tesorería (BTP, BTU y CHI) al inicio y al cierre de cada año, 2014-2024.
Fuente: DIPRES, respuesta SAIP 4194 (hoja "Detalle"; validado contra la hoja "Stocks").

Notas de diseño:
- Una fila por bono y año, incluidos los años sin movimientos (filas "s/m en AAAA" de la fuente).
- stock_inicial viene de la fuente; stock_final se calcula como
  stock_inicial + emisiones − amortizaciones, y el transform verifica que calce con la fuente y que
  el stock final de un año sea el stock inicial del siguiente.
- Montos en unidades de la moneda de denominación (no millones), tal como vienen en la fuente.
"""

from django.db import models

from .bono_tesoreria_movimiento import MonedaBono


class BonoTesoreriaStockQuerySet(models.QuerySet):
    def total_por_moneda(self):
        """Stock final sumado por año y moneda (en unidades de cada moneda)."""
        return (
            self.values("anio", "moneda")
            .annotate(stock_final=models.Sum("stock_final"))
            .order_by("anio", "moneda")
        )

    def vigentes_al_cierre(self, anio):
        """Bonos con stock final positivo al cierre de `anio`."""
        return self.filter(anio=anio, stock_final__gt=0)


class BonoTesoreriaStock(models.Model):
    nemotecnico = models.CharField(max_length=20)
    moneda = models.CharField(max_length=3, choices=MonedaBono.choices)
    anio_vencimiento = models.PositiveSmallIntegerField()
    anio = models.PositiveSmallIntegerField()
    stock_inicial = models.DecimalField(max_digits=20, decimal_places=2)
    stock_final = models.DecimalField(max_digits=20, decimal_places=2)

    fuente = models.CharField(max_length=50, default="dipres_saip_4194")
    fecha_carga = models.DateTimeField(auto_now_add=True)

    objects = BonoTesoreriaStockQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["nemotecnico", "anio"], name="uniq_bono_tesoreria_stock")
        ]
        indexes = [models.Index(fields=["anio", "moneda"])]

    def __str__(self):
        return f"{self.anio} | {self.nemotecnico}: {self.stock_inicial} → {self.stock_final}"