# -*- coding: utf-8 -*-
import base64

from odoo import fields, models, _
from odoo.exceptions import UserError

from ..models.common import RECORD_STATES
from ..reports import report_xlsx


class SvRetentionReportWizard(models.TransientModel):
    _name = 'sv.retention.report.wizard'
    _description = 'Reportes de retenciones de renta'

    report_type = fields.Selection(
        [('monthly', 'Reporte mensual (detalle)'), ('annual', 'Reporte anual por beneficiario'),
         ('accounting', 'Reporte contable')],
        string="Reporte", required=True, default='monthly')
    output = fields.Selection([('pdf', 'PDF'), ('xlsx', 'Excel')], string="Formato", required=True, default='pdf')
    company_ids = fields.Many2many('res.company', string="Compañías", required=True,
                                   default=lambda self: self.env.company)
    date_from = fields.Date(string="Desde", required=True,
                            default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(string="Hasta", required=True, default=fields.Date.context_today)
    period_id = fields.Many2one('sv.retention.period', string="Período fiscal",
                                help="Si se elige, se usan sus retenciones en lugar del rango de fechas.")
    retention_type_ids = fields.Many2many('sv.retention.type', string="Tipos de retención")
    partner_ids = fields.Many2many('res.partner', string="Beneficiarios")
    state = fields.Selection([('all', 'Todos menos canceladas')] + RECORD_STATES, string="Estado",
                             required=True, default='all')
    file_data = fields.Binary(readonly=True)
    file_name = fields.Char(readonly=True)

    def _sv_records(self):
        self.ensure_one()
        if self.period_id:
            domain = [('period_id', '=', self.period_id.id)]
        else:
            if self.date_from > self.date_to:
                raise UserError(_("La fecha inicial es posterior a la final."))
            domain = [('company_id', 'in', self.company_ids.ids), ('date', '>=', self.date_from),
                      ('date', '<=', self.date_to)]
        if self.retention_type_ids:
            domain.append(('retention_type_id', 'in', self.retention_type_ids.ids))
        if self.partner_ids:
            domain.append(('partner_id', 'in', self.partner_ids.ids))
        domain.append(('state', '!=', 'cancel') if self.state == 'all' else ('state', '=', self.state))
        records = self.env['sv.retention.record'].search(domain, order='date, beneficiary_name, id')
        if not records:
            raise UserError(_("No hay retenciones con esos filtros."))
        return records

    def action_print(self):
        self.ensure_one()
        records = self._sv_records()
        if self.output == 'pdf':
            report = {
                'monthly': 'sv_retenciones_renta.action_report_retention_monthly',
                'annual': 'sv_retenciones_renta.action_report_retention_annual',
                'accounting': 'sv_retenciones_renta.action_report_retention_accounting',
            }[self.report_type]
            return self.env.ref(report).report_action(records)
        builder = {
            'monthly': report_xlsx.build_monthly,
            'annual': report_xlsx.build_annual,
            'accounting': report_xlsx.build_accounting,
        }[self.report_type]
        content = builder(self.env, records, title=dict(self._fields['report_type'].selection)[self.report_type])
        self.write({'file_data': base64.b64encode(content),
                    'file_name': 'retenciones_%s_%s.xlsx' % (self.report_type, fields.Date.context_today(self))})
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/sv.retention.report.wizard/%s/file_data/%s?download=true' % (self.id, self.file_name),
            'target': 'self',
        }
