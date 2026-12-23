# -- coding: utf-8 --
{
    'name': "Custom_report_ventas",

    'summary': """
       Modificaciones """,

    'description': """
    Modulo para reportes de ventas    $uicideboy$ --Eulogy--
    """,

    'author': "Edward Morales",
    'website': "",

    # Categoría del módulo
    'category': 'Uncategorized',
    'version': '15.0',

    # Módulos requeridos para el funcionamiento
    'depends': [
        'base',
        'product',
        'account',
        'stock'
    ],

    # Archivos de datos cargados siempre
    'data': [
        'views/formato_papel.xml',
        'views/view2.xml',
        'report/presupuesto_pedido.xml',
        # 'security/ir.model.access.csv',
        # 'views/aging_wizard_pagar_views.xml',
        # 'views/aging_wizard_views.xml',
        # 'report/aging_report_template.xml',
        # 'report/aging_report_pagar_template.xml'
        
    ],

    # Archivos de demostración cargados en modo demo
    'demo': [
        'demo/demo.xml',
    ],


    'installable': True,
    'application': False,
}
