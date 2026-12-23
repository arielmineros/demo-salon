# -*- coding: utf-8 -*-
{
    'name': "sv_citas",
    'summary': """Gestión de citas genéricas para cualquier tipo de cliente""",
    'description': """
        Agenda de citas generales: tipos de cita, responsables, clientes,
        calendario, estados (borrador, confirmada, en curso, realizada,
        cancelada, no asistió) y validación de traslape de horarios.
    """,
    'author': "",
    'website': "",
    'category': 'Services',
    'version': '18.0.1.0.0',
    'depends': ['base', 'mail'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/data.xml',
        'views/cita_tipo_views.xml',
        'views/cita_views.xml',
        'views/menus.xml',
    ],
    'application': True,
    'installable': True,
    'license': 'LGPL-3',
}
