# models/mi_modelo.py
import logging
from odoo import models, api, fields
from datetime import timedelta

_logger = logging.getLogger(__name__)

class MiModelo(models.Model):
    _inherit = 'account.move'

    dte_rechazado_cron_job = fields.Boolean(string="DTE Rechazado por CRON", default=False)
    dte_error_cron_job = fields.Boolean(string="DTE con error", default=False)

    @api.model
    def tramitarDtes(self):
        print("-------- Ejecutando CRON tramitarDtes --------")

        facturas = self.search([
            ('state', '=', 'posted'),
            ('payment_state', '=', 'paid'),
            ('dte_estado', '!=','PROCESADO'),
            ('dte_rechazado_cron_job', '=', False),
            ('proceso_invalidacion', '=', False),
            
        ])
        print('-------------------------------------------------------------111111111111111111111111111111111111111111111111111111')

        print(f"Se encontraron {len(facturas)} facturas candidatas para tramitar.")
        print('-------------------------------------------------------------111111111111111111111111111111111111111111111111111111')

        for factura in facturas:
            try:
                print(f"Tramitando factura: {factura.name}")
                factura.generar_fe()

                if factura.dte_estado and factura.dte_estado.upper() == "RECHAZADO":
                    factura.dte_rechazado_cron_job = True
                    print(f"⚠️ Factura {factura.name} fue rechazada. Marcada como rechazada por cron.")
                else:
                    factura.dte_rechazado_cron_job = False  

            except Exception as e:
                factura.dte_error_cron_job = True  
                _logger.error(f"❌ Error al tramitar factura {factura.name}: {str(e)}")
                print(f"❌ Error al tramitar factura {factura.name}: {str(e)}")
        self.action_notification()
            
    # def rechazadasNotificacion(self):
    #     print("-------- Ejecutando ACCIÓN MANUAL rechazadasNotificacion --------")
    #     facturasRechazadas = self.search([
    #         ('state', '=', 'posted'),
    #         ('dte_estado', '=', 'RECHAZADO'),
    #     ])

    #     numerofacturas = len(facturasRechazadas)
    #     print('-------------------------------------------------------------')
    #     print(f"Se encontraron {numerofacturas} facturas rechazadas para notificar.")
    #     print(facturasRechazadas)

    #     return {
    #         'type': 'ir.actions.client',
    #         'tag': 'display_notification',
    #         'params': {
    #             'title': '⚠️ Error al tramitar DTE',
    #             'message': f'Se encontraron {numerofacturas} facturas rechazadas para notificar.',
    #             'type': 'danger',
    #             'sticky': True,
    #         }
    #     }

  
    def action_notification(self):
        group = self.env.ref('sv_fe.admin_sv_fe') 
        facturasRechazadas = self.search([
             ('state', '=', 'posted'),
             ('dte_estado', '=', 'RECHAZADO'),
         ])
        numerofacturas = len(facturasRechazadas)
        if not group:
            raise ValueError("Grupo no encontrado. Verifica el xml_id.")
       
        users = group.users
        for user in users:
            if user.partner_id:
                if numerofacturas > 0:
                    notification_info = {
                        'type': 'danger',
                        'title': "⚠️ Error hay DTE RECHAZADOS",  
                        'message': f'Se encontraron {numerofacturas} facturas rechazadas.',
                        'sticky': True,
                    }
                    self.env['bus.bus']._sendone(user.partner_id, 'simple_notification', notification_info)

  
     

      