# -*- coding: utf-8 -*-
{
    'name': "sv_citas_web",
    'summary': """Agendamiento de citas en línea desde el sitio web y portal del cliente""",
    'description': """
Permite que los clientes agenden sus citas por su cuenta desde el sitio web:

* Servicios publicados (tipos de cita) con imagen, descripción, duración y precio.
* Disponibilidad calculada al momento a partir de los horarios de atención de
  cada responsable, las citas ya agendadas y los bloqueos de agenda.
* Servicios agrupados en categorías (Cabello, Uñas, Masajes...).
* El cliente elige categoría, uno o varios servicios, profesional (o uno al azar),
  día y hora; inicia sesión o se registra y confirma.
* Portal "Mis citas": lista, detalle, mensajes con el negocio y cancelación con
  anticipación configurable.
* Confirmación automática o manual con correo al cliente, y aviso al responsable.
    """,
    'author': "",
    'website': "",
    'category': 'Services',
    'version': '18.0.1.3.0',
    'depends': ['sv_citas', 'website', 'portal'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/website_data.xml',
        'data/mail_template.xml',
        'views/categoria_views.xml',
        'views/backend_views.xml',
        'views/templates_web.xml',
        'views/templates_portal.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'sv_citas_web/static/src/scss/agendar.scss',
            'sv_citas_web/static/src/js/agendar.js',
        ],
    },
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
