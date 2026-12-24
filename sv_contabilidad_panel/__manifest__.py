# -*- coding: utf-8 -*-
{
    'name': "Contabilidad - Panel financiero",

    'summary': """
        Mueve el Financial Dashboard de Facturación a Contabilidad
      """,

    'description': """
        Módulo puente entre sv_contabilidad y sv_panel_eh. Se instala solo
        cuando ambos están instalados, así ninguno de los dos depende del otro.
        Al desinstalar, el panel vuelve a Facturación.
    """,

    'author': "",
    'website': "",

    'category': 'Accounting/Accounting',
    'version': '18.0.1.0.0',

    'depends': ['sv_contabilidad', 'sv_panel_eh'],

    'data': [
        'views/menus.xml',
    ],
    'auto_install': True,
    'uninstall_hook': '_regresar_panel_a_facturacion',
    'license': 'LGPL-3',
}
