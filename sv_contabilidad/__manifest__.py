# -*- coding: utf-8 -*-
{
    'name': "Contabilidad",

    'summary': """
        Separa la contabilidad de la facturación en su propia aplicación
      """,

    'description': """
        Crea la aplicación "Contabilidad" con su propio ícono y mueve a ella los
        menús Contabilidad (asientos y apuntes), Informes y Configuración que el
        módulo account pone dentro de Facturación. En Facturación quedan el
        tablero, Clientes y Proveedores.

        No copia menús ni cambia permisos: los menús que otros módulos cuelgan
        de esas secciones se mueven con ellas, y cada menú conserva sus grupos.
        Al desinstalar, los menús vuelven a Facturación.
    """,

    'author': "",
    'website': "",

    'category': 'Accounting/Accounting',
    'version': '18.0.1.0.0',

    'depends': ['account'],

    'data': [
        'views/menus.xml',
    ],
    'uninstall_hook': '_restaurar_menus_facturacion',
    'application': True,
    'license': 'LGPL-3',
}
