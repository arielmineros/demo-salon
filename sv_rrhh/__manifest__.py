{
    'name': 'El Salvador - Recursos Humanos y Planilla',
    'version': '18.0.1.3.0',
    'category': 'Human Resources/Payroll',
    'summary': 'Planilla de Biggest para El Salvador (ISSS, AFP, renta, préstamos, aguinaldo, Quincena 25)',
    'description': """
Localización de Recursos Humanos para El Salvador (Odoo 18 Community, om_hr_payroll)
====================================================================================

Planilla de Biggest (Servicios de Alimentos): las reglas y estructuras del Odoo 14 de la empresa,
sin duplicarlas por departamento. Base técnica: port del sv_rrhh de IPCOM 19.0 a om_hr_payroll.

* Datos del empleado: DUI, NIT, NUP, ISSS, AFP/IPSFA, beneficiarios, "no cotiza ISSS" y
  "otorgar Quincena 25 completa". Contrato: viáticos y servicios profesionales (honorarios).
* Planilla ordinaria: llegadas tarde, salario, horas extras, horas nocturnas, horas asueto,
  comisiones, viáticos con bono renta, ISSS, AFP/IPSFA, renta (honorarios al 10 %), préstamos,
  Procuraduría, otros descuentos y aportes patronales. La 2.ª quincena recalcula ISSS y renta
  sobre el mes.
* Planillas de vacaciones (pago anticipado con 30 %) e incapacidades (75 %).
* Aguinaldo (con viáticos y renta del 10 % sobre el exceso), Quincena 25 y liquidación.
* Tasas, topes y tablas configurables como parámetros por fecha.
* Cuentas contables por departamento en las reglas y por institución en los préstamos.
* Reporte de vacaciones, permisos e incapacidades.
* Análisis de nóminas (pivote/gráfico por empleado, departamento, regla y lote).
* Planilla Mensual: consolidado del mes por empleado, archivo del ISSS y reportes de renta, planilla mensual,
  patronal y Planilla Única (PDF, Excel y CSV).
    """,
    'author': 'IPCOM',
    'website': 'https://ipcomla.net',
    'depends': ['hr_contract', 'hr_holidays', 'om_hr_payroll', 'om_hr_payroll_account'],
    'external_dependencies': {'python': ['num2words', 'xlsxwriter']},
    'data': [
        'security/ir.model.access.csv',
        'security/sv_payroll_analysis_security.xml',
        'security/sv_planilla_mensual_security.xml',
        'data/sv_afp_data.xml',
        'data/sv_rule_parameter_data.xml',
        'data/hr_salary_rule_category_data.xml',
        'data/hr_payroll_structure_data.xml',
        'data/sv_payslip_input_type_data.xml',
        'data/sv_financial_institution_data.xml',
        'data/hr_leave_type_data.xml',
        'data/resource_calendar_data.xml',
        'data/resource_calendar_leaves_data.xml',
        'data/ir_cron_data.xml',
        'data/ir_config_parameter_data.xml',
        'data/salary_rules/hr_salary_rule_regular_data.xml',
        'data/salary_rules/hr_salary_rule_aguinaldo_data.xml',
        'data/salary_rules/hr_salary_rule_severance_data.xml',
        'data/salary_rules/hr_salary_rule_quincena25_data.xml',
        'data/salary_rules/hr_salary_rule_vacation_sick_leave_data.xml',
        'report/report_paperformat_data.xml',
        'report/hr_payslip_receipt_templates.xml',
        'data/mail_template_data.xml',
        'report/hr_payslip_settlement_templates.xml',
        'report/hr_payslip_run_planilla_templates.xml',
        'report/hr_employee_certificate_templates.xml',
        'report/sv_planilla_mensual_isss_templates.xml',
        'report/sv_planilla_mensual_reportes_templates.xml',
        'views/sv_catalog_views.xml',
        'views/hr_employee_views.xml',
        'views/hr_contract_views.xml',
        'views/hr_leave_type_views.xml',
        'views/hr_payslip_views.xml',
        'views/sv_salary_attachment_views.xml',
        'views/res_company_views.xml',
        'views/ausencias_reporte.xml',
        'views/ausencias_reporte_wizard.xml',
        'views/sv_payroll_analysis_report_views.xml',
        'wizard/sv_planilla_mensual_reporte_wizard_views.xml',
        'views/sv_planilla_mensual_views.xml',
        'views/sv_rrhh_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'sv_rrhh/static/src/xml/breadcrumbs.xml',
        ],
    },
    'uninstall_hook': 'uninstall_hook',
    'installable': True,
    'license': 'OPL-1',
}
