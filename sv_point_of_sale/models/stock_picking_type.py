from odoo import api, fields, models


class StockPickingType(models.Model):
    _inherit = 'stock.picking.type'

    pos_location_src_id = fields.Integer(
        string="ID de ubicación de origen (POS)",
        compute='_compute_pos_location_src_id',
        help="Copia no-relacional de default_location_src_id para el POS. "
             "El campo original es un Many2one a stock.location, que no es "
             "un modelo cargado al POS, así que el frontend nunca podía "
             "resolverlo (llegaba undefined). Este campo entero simple sí "
             "viaja con su valor real.",
    )

    @api.depends('default_location_src_id')
    def _compute_pos_location_src_id(self):
        for picking_type in self:
            picking_type.pos_location_src_id = picking_type.default_location_src_id.id or False

    @api.model
    def _load_pos_data_fields(self, config_id):
        """Incluir la ubicación de origen para que el POS pueda validar
        el stock de la bodega propia de cada punto de venta."""
        fields_list = super()._load_pos_data_fields(config_id)
        if 'pos_location_src_id' not in fields_list:
            fields_list.append('pos_location_src_id')
        return fields_list
