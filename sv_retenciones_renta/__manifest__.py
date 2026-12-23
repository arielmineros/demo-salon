# -*- coding: utf-8 -*-
{
    'name': 'Gestión de Retenciones de Impuesto sobre la Renta – El Salvador',
    'version': '18.0.1.0.0',
    'category': 'Accounting/Localizations',
    'summary': 'Retenciones de renta de proveedores y nómina, períodos, anexo F-14 e informe anual F-910',
    'description': """
Retenciones del Impuesto sobre la Renta (El Salvador)
=====================================================

* Catálogo de tipos de retención con porcentajes por vigencia y catálogo de códigos de ingreso
  (apéndice del manual F-14 v16 del Ministerio de Hacienda).
* Retenciones de proveedores: se registran al publicar la factura de compra a partir de las
  líneas del impuesto de ISR (la factura ya contiene el asiento; no se duplica).
* Retenciones de nómina (om_hr_payroll / sv_rrhh): se generan desde los recibos confirmados con
  las reglas salariales configuradas; se vinculan al asiento de nómina sin contabilizar de nuevo.
* Retenciones manuales con asiento propio, reversión y conciliación con la cuenta por pagar.
* Períodos fiscales mensuales, anexo de retenciones F-14 (estructura del manual v16, octubre
  2025) e informe anual F-910 (estructura del manual DGII vigente desde el ejercicio 2022).
* Reportes PDF y Excel mensual, anual y contable.

Lea README.md antes de configurar.
    """,
    'author': 'IPCOM',
    'website': 'https://ipcomla.net',
    'license': 'OPL-1',
    'depends': [
        'account',
        'hr',
        'om_hr_payroll',
        'om_hr_payroll_account',
        'sv_partner',
        'sv_accounting',
        'sv_fe',
        'sv_rrhh',
    ],
    'external_dependencies': {'python': ['xlsxwriter']},
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/sequences.xml',
        'data/income_code_data.xml',
        'data/retention_data.xml',
        'reports/retention_reports.xml',
        'reports/retention_templates.xml',
        'views/retention_type_views.xml',
        'views/retention_record_views.xml',
        'views/retention_period_views.xml',
        'views/retention_f14_views.xml',
        'views/retention_f910_views.xml',
        'views/account_move_views.xml',
        'views/account_payment_views.xml',
        'views/hr_payslip_views.xml',
        'views/res_country_views.xml',
        'views/res_config_settings_views.xml',
        'wizard/payroll_retention_wizard_views.xml',
        'wizard/f14_export_wizard_views.xml',
        'wizard/f910_export_wizard_views.xml',
        'wizard/retention_report_wizard_views.xml',
        'views/menu_views.xml',
    ],
    'demo': [
        'demo/demo_data.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': True,
}
