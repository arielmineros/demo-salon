"""Tipos de entrada del recibo (horas extra, comisiones, descuentos...).

om_hr_payroll solo tiene líneas de entrada con código escrito a mano; aquí se eligen de un
catálogo para que el código siempre coincida con el que esperan las reglas salariales.
"""
from odoo import api, fields, models


class SvPayslipInputType(models.Model):
    _name = 'sv.payslip.input.type'
    _description = 'Tipo de entrada de nómina'
    _order = 'sequence, name'

    name = fields.Char(string="Nombre", required=True)
    code = fields.Char(string="Código", required=True, help="Código que leen las reglas salariales.")
    sequence = fields.Integer(default=10)
    is_quantity = fields.Boolean(
        string="Es cantidad",
        help="El monto que se ingresa es una cantidad (horas o días) y no un valor en dinero.")
    available_in_attachments = fields.Boolean(
        string="Disponible en retenciones",
        help="Se puede usar en las retenciones periódicas del empleado (FSV, bancos, Procuraduría...).")
    active = fields.Boolean(default=True)

    _sql_constraints = [
        ('sv_payslip_input_type_code_unique', 'unique(code)', "Ya existe un tipo de entrada con ese código."),
    ]


class HrPayslipInput(models.Model):
    _inherit = 'hr.payslip.input'

    input_type_id = fields.Many2one('sv.payslip.input.type', string="Tipo", ondelete='restrict')
    # Sin readonly en el modelo: el formulario debe guardar el vínculo que pone el onchange
    # (la vista lo muestra de solo lectura con force_save). Sin él la retención se duplicaría.
    sv_attachment_id = fields.Many2one(
        'sv.salary.attachment', string="Retención", ondelete='set null', index='btree_not_null')

    @api.onchange('input_type_id')
    def _onchange_input_type_id(self):
        if self.input_type_id:
            self.code = self.input_type_id.code
            self.name = self.input_type_id.name
        # om_hr_payroll exige el contrato en cada entrada: es el de la nómina
        if not self.contract_id and self.payslip_id.contract_id:
            self.contract_id = self.payslip_id.contract_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            input_type = self.env['sv.payslip.input.type'].browse(vals.get('input_type_id'))
            if input_type:
                vals.setdefault('code', input_type.code)
                vals.setdefault('name', input_type.name)
            if not vals.get('contract_id') and vals.get('payslip_id'):
                payslip = self.env['hr.payslip'].browse(vals['payslip_id'])
                vals['contract_id'] = payslip.contract_id.id
        return super().create(vals_list)
