# -*- coding: utf-8 -*-
from odoo import api, fields, models


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    sv_retention_ids = fields.Many2many(
        'sv.retention.record', string="Retenciones de renta", compute='_compute_sv_retention_ids',
        help="Retenciones de las facturas que concilia este pago. Solo se consultan: el pago no genera "
             "ni modifica retenciones.")
    sv_retention_count = fields.Integer(string="Retenciones", compute='_compute_sv_retention_ids')

    @api.depends('reconciled_bill_ids')
    def _compute_sv_retention_ids(self):
        Record = self.env['sv.retention.record']
        for payment in self:
            records = Record.search([('invoice_id', 'in', payment.reconciled_bill_ids.ids)]) \
                if payment.reconciled_bill_ids else Record
            payment.sv_retention_ids = records
            payment.sv_retention_count = len(records)

    def action_sv_view_retentions(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sv_retenciones_renta.action_sv_retention_record')
        action['domain'] = [('id', 'in', self.sv_retention_ids.ids)]
        action['context'] = {'create': False}
        return action
