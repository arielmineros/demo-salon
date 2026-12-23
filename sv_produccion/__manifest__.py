# -*- coding: utf-8 -*-
{
    'name': "sv_produccion",
    'summary': """
        Personalizaciones de Fabricación (MRP)""",
    'description': """
        - Reporte de Orden de Producción: columna "Consumo real" (solo en
          borrador) para registro manual de los operarios y espacio de firmas
          para el encargado de digitación y el jefe de producción.
        - Correlativo en las líneas de componentes de la orden de producción
          (modelo, vista y reporte).
    """,
    'category': 'Manufacturing',
    'version': '18.0.1.1.0',
    'depends': ['mrp'],
    'data': [
        'views/mrp_production_views.xml',
        'reports/report_mrporder.xml',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
