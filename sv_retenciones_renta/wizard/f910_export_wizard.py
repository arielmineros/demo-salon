# -*- coding: utf-8 -*-
from odoo import fields, models


class SvRetentionF910Wizard(models.TransientModel):
    _name = 'sv.retention.f910.wizard'
    _description = 'Preparar informe anual F-910'

    company_id = fields.Many2one('res.company', string="Compañía", required=True,
                                 default=lambda self: self.env.company)
    year = fields.Integer(string="Ejercicio", required=True,
                          default=lambda self: fields.Date.context_today(self).year - 1)

    def action_prepare(self):
        """Busca o crea el informe del ejercicio y calcula sus líneas desde las retenciones declaradas."""
        self.ensure_one()
        F910 = self.env['sv.retention.f910']
        f910 = F910.search([('company_id', '=', self.company_id.id), ('year', '=', self.year)], limit=1) or \
            F910.create({'company_id': self.company_id.id, 'year': self.year})
        if f910.state == 'draft':
            f910.action_compute_lines()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'sv.retention.f910',
            'res_id': f910.id,
            'view_mode': 'form',
        }
