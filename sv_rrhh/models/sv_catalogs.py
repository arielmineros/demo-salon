"""Catálogos de RRHH de El Salvador: AFP, instituciones financieras y beneficiarios."""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class SvAfp(models.Model):
    _name = 'sv.afp'
    _description = 'Administradora de fondos de pensiones'
    _order = 'name'

    name = fields.Char(required=True)
    code = fields.Char(help="Código de la institución en el archivo de Planilla Única (p. ej. COF, MAX).")
    regime = fields.Selection(
        [('afp', 'Sistema de Ahorro para Pensiones (AFP)'), ('ipsfa', 'IPSFA')],
        required=True, default='afp',
        help="Determina las tasas de cotización aplicadas (parámetro 'sv_pension').")
    active = fields.Boolean(default=True)


class SvFinancialInstitution(models.Model):
    _name = 'sv.financial.institution'
    _description = 'Institución financiera'
    _order = 'name'

    name = fields.Char(required=True)
    partner_id = fields.Many2one('res.partner', string="Contacto")
    account_id = fields.Many2one(
        'account.account', string="Cuenta contable", domain=[('deprecated', '=', False)],
        help="Pasivo donde se contabiliza lo retenido para esta institución. Si está vacía, se usan "
             "las cuentas de la regla salarial (por departamento).")
    # Como en el Odoo 14, el préstamo solo pide la institución: ella decide qué regla lo descuenta
    input_type_id = fields.Many2one(
        'sv.payslip.input.type', string="Tipo de descuento", required=True, ondelete='restrict',
        domain=[('available_in_attachments', '=', True)],
        default=lambda self: self.env.ref('sv_rrhh.input_bank_loan', raise_if_not_found=False),
        help="Regla que descuenta los préstamos de esta institución y columna de la planilla "
             "(\"Descuentos préstamos\" u \"Otros descuentos\").")
    active = fields.Boolean(default=True)


class SvEmployeeBeneficiary(models.Model):
    _name = 'sv.employee.beneficiary'
    _description = 'Beneficiario del empleado'
    _order = 'employee_id, percentage desc'

    employee_id = fields.Many2one('hr.employee', required=True, index=True, ondelete='cascade')
    name = fields.Char(string="Nombre", required=True)
    relationship = fields.Char(string="Parentesco")
    birthday = fields.Date(string="Fecha de nacimiento")
    percentage = fields.Float(string="Porcentaje")

    @api.constrains('percentage')
    def _check_percentage(self):
        for beneficiary in self:
            if not 0 <= beneficiary.percentage <= 100:
                raise ValidationError(self.env._("El porcentaje del beneficiario debe estar entre 0 y 100."))

    @api.constrains('employee_id', 'percentage')
    def _check_total_percentage(self):
        for employee in self.employee_id:
            if sum(employee.sv_beneficiary_ids.mapped('percentage')) > 100:
                raise ValidationError(self.env._(
                    "La suma de porcentajes de los beneficiarios de %(employee)s supera el 100%%.",
                    employee=employee.name))
