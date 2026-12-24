# -*- coding: utf-8 -*-
{
    'name': "sv_citas",
    'summary': """Agenda de citas con productos, inventario y facturación para
        estéticas, salones y comercios""",
    'description': """
        Agenda de citas para cualquier negocio de servicios (estética, salón,
        barbería, spa, taller, tienda):

        * Tipos de cita con servicio a cobrar, kit de productos, duración,
          política de facturación y días para la próxima visita.
        * Productos y servicios por cita con lista de precios, impuestos,
          descuentos, lotes y consumo interno (insumos que no se cobran).
        * Descuento automático del inventario al finalizar la cita.
        * Facturación según política: al finalizar, en cualquier momento,
          por anticipado o sin factura; cortesías con aprobación.
        * Flujo de atención: confirmada, llegada, en curso, pausa, por
          facturar y realizada, con tiempos de espera y de atención.
        * Cabinas/estaciones con validación de traslape de horarios.
        * Cancelación con motivo, reprogramación en lote, recordatorios por
          correo, cierre automático de citas vencidas y seguimiento de la
          próxima visita.
        * Comprobante PDF, envío por correo, historial en el contacto y
          análisis de citas.
    """,
    'author': "",
    'website': "",
    'category': 'Services',
    'version': '18.0.2.1.2',
    'depends': ['base', 'mail', 'account', 'stock'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'report/cita_report.xml',
        'data/data.xml',
        'data/mail_template.xml',
        'data/cron.xml',
        'views/cita_tipo_views.xml',
        'views/cita_config_views.xml',
        'views/cita_views.xml',
        'views/vinculos_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
    ],
    'application': True,
    'installable': True,
    'license': 'LGPL-3',
}
