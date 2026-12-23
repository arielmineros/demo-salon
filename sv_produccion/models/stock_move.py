# -*- coding: utf-8 -*-
from odoo import api, fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    sv_correlativo = fields.Integer(
        string='N°',
        compute='_compute_sv_correlativo',
        help='Correlativo de la línea dentro de los componentes de la orden de producción.',
    )

    @api.depends(
        'raw_material_production_id.move_raw_ids',
        'raw_material_production_id.move_raw_ids.sequence',
    )
    def _compute_sv_correlativo(self):
        correlativos = {}
        for production in self.raw_material_production_id:
            # Mismo orden que stock.move (_order = 'sequence, id'); las líneas
            # nuevas aún sin guardar quedan al final.
            lineas = production.move_raw_ids.sorted(
                key=lambda m: (m.sequence, m._origin.id or float('inf'))
            )
            for numero, linea in enumerate(lineas, start=1):
                correlativos[linea] = numero
        for move in self:
            move.sv_correlativo = correlativos.get(move, 0)
