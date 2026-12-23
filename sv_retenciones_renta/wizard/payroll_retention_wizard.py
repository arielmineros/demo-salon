# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class SvRetentionPayrollWizard(models.TransientModel):
    _name = 'sv.retention.payroll.wizard'
    _description = 'Generar retenciones desde la nómina'

    company_id = fields.Many2one('res.company', string="Compañía", required=True,
                                 default=lambda self: self.env.company)
    date_from = fields.Date(string="Desde", required=True,
                            default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(string="Hasta", required=True, default=fields.Date.context_today)
    struct_ids = fields.Many2many('hr.payroll.structure', string="Estructuras salariales",
                                  help="Vacío: las de Ajustes (o todas si allí no hay ninguna).")
    employee_ids = fields.Many2many('hr.employee', string="Empleados", help="Vacío: todos.")
    payslip_count = fields.Integer(string="Recibos sin retención", compute='_compute_payslips')

    @api.onchange('company_id')
    def _onchange_company_id(self):
        self.struct_ids = self.company_id.sv_ret_struct_ids

    def _sv_payslips(self):
        self.ensure_one()
        domain = [
            ('company_id', '=', self.company_id.id),
            ('state', '=', 'done'),
            ('date_to', '>=', self.date_from),
            ('date_to', '<=', self.date_to),
        ]
        structures = self.struct_ids or self.company_id.sv_ret_struct_ids
        if structures:
            domain.append(('struct_id', 'in', structures.ids))
        if self.employee_ids:
            domain.append(('employee_id', 'in', self.employee_ids.ids))
        # sudo: el usuario de retenciones puede no tener acceso a la nómina; solo se leen los recibos de la
        # compañía elegida para registrar sus retenciones.
        slips = self.env['hr.payslip'].sudo().search(domain)
        taken = self.env['sv.retention.record'].sudo().search(
            [('payslip_id', 'in', slips.ids), ('state', '!=', 'cancel')]).mapped('payslip_id')
        return slips - taken

    @api.depends('company_id', 'date_from', 'date_to', 'struct_ids', 'employee_ids')
    def _compute_payslips(self):
        for wizard in self:
            wizard.payslip_count = len(wizard._sv_payslips()) if wizard.date_from and wizard.date_to else 0

    def action_generate(self):
        self.ensure_one()
        if self.date_from > self.date_to:
            raise UserError(_("La fecha inicial es posterior a la final."))
        records = self._sv_payslips()._sv_create_retentions().sudo(False)
        if not records:
            raise UserError(_("No hay recibos confirmados sin retención en ese rango."))
        action = self.env['ir.actions.act_window']._for_xml_id('sv_retenciones_renta.action_sv_retention_record')
        action.update({
            'name': _("Retenciones de nómina generadas"),
            'domain': [('id', 'in', records.ids)],
            'context': {'create': False},
        })
        return action
