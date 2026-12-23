# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class odoosv_move_analitica(models.Model):
    _inherit = 'account.move'
    centro_costo_id = fields.Many2one('account.analytic.account', string="Centro de costo", ondelete="restrict")

    @api.onchange('centro_costo_id')
    def _onchange_centro_costo_id(self):
        if self.centro_costo_id:
            self._aplicar_centro_costo()

    def _aplicar_centro_costo(self):
        for r in self:
            lineas = r.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
            lineas.analytic_distribution = {str(r.centro_costo_id.id): 100}

    def action_aplicar_centro_costo(self):
        for r in self:
            if r.state != 'draft':
                raise ValidationError(_('Solo se puede aplicar el centro de costo en documentos en borrador'))
            if not r.centro_costo_id:
                raise ValidationError(_('Debe seleccionar un centro de costo'))
        self._aplicar_centro_costo()
        return True