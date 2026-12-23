# -*- coding: utf-8 -*-
{
    'name': "Quedan Test",

    'summary': """
        Quedan clientes y proveedores
      """,

    'description': """
       Generar quedan para cliente y para proveedores
    """,
    
    'author': "Gustavo Villalobos",
    'website': "",

    # Categories can be used to filter modules in modules listing
    'category': 'Uncategorized',
    'version': '18.0.1.0.1',

    # any module necessary for this one to work correctly
    'depends': ['base', 'mail', 'account', 'sv_fe'],

    # always loaded
    'data': [
        'data/data.xml',
        'report/formato_mem.xml',
        'security/ir.model.access.csv',
        'report/client_document.xml',
        'report/supplier_document.xml',
        'views/views.xml',
    ],
    # only loaded in demonstration mode
    'demo': [
        'demo/demo.xml',
    ],
     'images': [],
     'license':'LGPL-3',
}
