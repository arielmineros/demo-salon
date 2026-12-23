from odoo import models, fields,api

class PosOrderLine(models.Model):
    _inherit = 'pos.order.line'

    sent_to_kitchen = fields.Boolean(
        string="Enviado a Cocina", 
        default=False, 
        copy=False
    )
    cantidad_enviada_cocina = fields.Integer(
        string="Cantidad Enviada a Cocina", 
        default=0, 
        copy=False
    )
    @api.model
    def _load_pos_data_fields(self, config_id):
        params = super()._load_pos_data_fields(config_id)
        params += ['sent_to_kitchen', 'cantidad_enviada_cocina']
        return params

