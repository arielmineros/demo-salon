# -*- coding: utf-8 -*-
{
    'name': "accounting_reports",

    'summary': """
      """,

    'description': """
       
    """,
    
    'author': "Ariel Mineros",
    'website': "",

    # Categories can be used to filter modules in modules listing
    # Check https://github.com/odoo/odoo/blob/13.0/odoo/addons/base/data/ir_module_category_data.xml
    # for the full list
    'category': 'Uncategorized',
    'version': '15.0',

    # any module necessary for this one to work correctly
    'depends': ['base','product','account','sv_accounting'],

    # always loaded
    'data': [
        'views/views.xml',
        'views/report_views.xml',
        'views/qweb/aging_wizard_views.xml',
        'views/qweb/aging_wizard_pagar_views.xml',
        'views/qweb/aging_report_template.xml',
        'views/qweb/aging_report_pagar_template.xml',   
        'views/qweb/resumen_compras_template.xml',
        'views/qweb/reporte_retencion_template.xml',
        'views/account_config.xml',
        #'views/anexo2_dte_view.xml',
        'security/ir.model.access.csv',
        'data/data.xml',
    ],
    'external_dependencies':{
        'python': ['pandas']
    },
    # only loaded in demonstration mode
    'demo': [
        'demo/demo.xml',
    ],
     'images': [],
}
