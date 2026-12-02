"""Funciones de modelamiento usadas por los notebooks 001+ (y, más adelante, por pipelines/ml_pipeline.py).

Módulos:
- series.py         lee series desde la base de datos (es el único que importa modelos de Django).
- procesos.py       procesos estocásticos: AR(1), simulación, sorpresas correlacionadas, percentiles.
- curva_tasas.py    curva local de tasas: empalmes, factores, spreads, armado de la curva, precio de un bono.
- dinamica_deuda.py descomposición de la deuda/PIB y del ajuste stock-flujo (notebook 002).

Solo series.py toca la base; el resto recibe y devuelve objetos de pandas/numpy, así se puede probar sin Django.
"""