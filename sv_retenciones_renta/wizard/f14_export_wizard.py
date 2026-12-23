# -*- coding: utf-8 -*-
from odoo import fields, models

from ..models.common import MONTHS


class SvRetentionF14Wizard(models.TransientModel):
    _name = 'sv.retention.f14.wizard'
    _description = 'Preparar declaración F-14'

    company_id = fields.Many2one('res.company', string="Compañía", required=True,
                                 default=lambda self: self.env.company)
    year = fields.Integer(string="Año", required=True, default=lambda self: fields.Date.context_today(self).year)
    month = fields.Selection(MONTHS, string="Mes", required=True,
                             default=lambda self: str(fields.Date.context_today(self).month))
    load_records = fields.Boolean(string="Cargar las retenciones del mes", default=True)

    def action_prepare(self):
        """Busca o crea el período y su F-14, carga las retenciones y calcula las líneas."""
        self.ensure_one()
        Period = self.env['sv.retention.period']
        period = Period.search([('company_id', '=', self.company_id.id), ('year', '=', self.year),
                                ('month', '=', self.month)], limit=1) or \
            Period.create({'company_id': self.company_id.id, 'year': self.year, 'month': self.month})
        if self.load_records and period.state == 'draft':
            period.action_load_records()
        f14 = period.f14_ids[:1] or self.env['sv.retention.f14'].create({'period_id': period.id})
        if f14.state == 'draft':
            f14.action_compute_lines()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'sv.retention.f14',
            'res_id': f14.id,
            'view_mode': 'form',
        }
