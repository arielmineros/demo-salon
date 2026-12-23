# -*- coding: utf-8 -*-
{
    'name': 'Reportes SV en visor interactivo',
    'version': '18.0.1.4.6',
    'category': 'Accounting/Accounting',
    'summary': 'Muestra los reportes de sv_reportes_pandas en el visor interactivo de sv_visor_eh',
    'description': """
Puente entre sv_reportes_pandas y sv_visor_eh
=============================================================
* Desde "Reportes Personalizados" el botón "Ver en pantalla" abre el reporte
  salvadoreño en el visor interactivo (filtros, desglose, búsqueda, PDF).
* El cálculo es el de sv_reportes_pandas (no se duplica lógica).
* "Exportar a Excel" del visor descarga el Excel con el formato salvadoreño.
* Quita la marca del proveedor ("Made with ... from Melbourne by ERP Heritage")
  del visor, el Panel financiero, los PDF y los Excel de eh.
* Tema azul marino / gris para el visor y el Panel (modo claro y oscuro, a elección del usuario).
* Panel contable de El Salvador (reemplaza el contenido del Panel financiero):
  impuestos del período (F07 IVA, F14 pago a cuenta, retenciones por enterar),
  excedente y cuadre del Balance General SV, liquidez, gráficas mensuales
  (ingresos, costos y gastos, IVA neto), "Requiere atención" con revisiones
  SV (DTE, NRC, tipos de documento, cuentas sin grupo, códigos de impuestos...)
  y accesos a los reportes SV.
* No modifica eh_account_* ni sv_reportes_pandas: solo los extiende.

Reportes incluidos: Balance General, Estado de Resultados, Anexos Estados Financieros, Balance de Comprobación, Libro Diario, Libro Mayor, Consulta por Cuenta, Mayor Auxiliar.
""",
    'author': 'Nahomy Reyes',
    'depends': ['sv_reportes_pandas', 'sv_fe', 'sv_base_eh', 'sv_visor_eh', 'sv_panel_eh'],
    'external_dependencies': {'python': ['pandas', 'openpyxl']},
    'data': [
        'data/eh_reports.xml',
        'views/report_wizard_views.xml',
        'views/marca_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'sv_reportes_eh/static/src/sv_viewer_patch.js',
            'sv_reportes_eh/static/src/sv_viewer_patch.xml',
            'sv_reportes_eh/static/src/sin_marca.xml',
            'sv_reportes_eh/static/src/tema_sv.scss',
            'sv_reportes_eh/static/src/panel_sv.scss',
            'sv_reportes_eh/static/src/bar_chart_sv.js',
            'sv_reportes_eh/static/src/bar_chart_sv.xml',
            'sv_reportes_eh/static/src/dashboard_sv.js',
            'sv_reportes_eh/static/src/dashboard_sv.xml',
        ],
    },
    'license': 'LGPL-3',
}
