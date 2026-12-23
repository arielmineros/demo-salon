import re

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.sv_rrhh.tools import amount_to_words, format_long_date

DUI_PATTERN = re.compile(r'^\d{9}$')  # 9 dígitos, sin guion (como en los contactos)


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    # Nombre legal desglosado (requerido por la Planilla Única)
    sv_first_name = fields.Char(string="Primer nombre", groups="hr.group_hr_user", tracking=True)
    sv_middle_name = fields.Char(string="Segundo nombre", groups="hr.group_hr_user", tracking=True)
    sv_first_surname = fields.Char(string="Primer apellido", groups="hr.group_hr_user", tracking=True)
    sv_second_surname = fields.Char(string="Segundo apellido", groups="hr.group_hr_user", tracking=True)
    sv_married_surname = fields.Char(string="Apellido de casada", groups="hr.group_hr_user", tracking=True)

    # Identificación
    sv_employee_code = fields.Char(string="Código de empleado", groups="hr.group_hr_user", copy=False)
    sv_dui = fields.Char(string="DUI", groups="hr.group_hr_user", tracking=True, copy=False)
    sv_dui_place = fields.Char(string="Lugar de expedición del DUI", groups="hr.group_hr_user")
    sv_dui_date = fields.Date(string="Fecha de expedición del DUI", groups="hr.group_hr_user")
    sv_nit = fields.Char(string="NIT", groups="hr.group_hr_user", tracking=True, copy=False)
    sv_isss_number = fields.Char(string="Número de afiliación ISSS", groups="hr.group_hr_user", tracking=True, copy=False)
    sv_isss_workplace = fields.Char(
        string="Correlativo centro de trabajo ISSS", groups="hr.group_hr_user",
        help="Correlativo del centro de trabajo ante el ISSS (3 dígitos), para el archivo de la Planilla Mensual.")
    sv_nup = fields.Char(string="NUP", groups="hr.group_hr_user", tracking=True, copy=False,
                         help="Número Único Previsional asignado por la AFP.")
    sv_afp_id = fields.Many2one('sv.afp', string="AFP", groups="hr.group_hr_user", tracking=True)
    sv_isss_exempt = fields.Boolean(
        string="No cotiza ISSS", groups="hr.group_hr_user", tracking=True,
        help="Pensionado que ya no cotiza al ISSS: la planilla no le descuenta ISSS ni calcula el "
             "aporte patronal. Si tampoco cotiza AFP, deje vacía la AFP.")
    sv_q25_full = fields.Boolean(
        string="Otorgar Quincena 25 completa", groups="hr.group_hr_user", tracking=True,
        help="Recibe la Quincena 25 completa aunque no tenga un año de servicio o gane más del tope.")
    sv_apply_night_hours = fields.Boolean(
        string="Aplicar horas nocturnas", groups="hr.group_hr_user", tracking=True,
        help="Solo a quien la tiene se le pagan las horas nocturnas ingresadas (como en Biggest).")
    sv_vacation_paid_in_advance = fields.Boolean(
        string="Vacaciones pagadas adelantadas", groups="hr.group_hr_user", tracking=True,
        help="La liquidación no paga vacaciones proporcionales.")
    sv_profession = fields.Char(string="Profesión u oficio", groups="hr.group_hr_user")
    sv_age = fields.Integer(string="Edad", compute='_compute_sv_age', groups="hr.group_hr_user")
    sv_beneficiary_ids = fields.One2many(
        'sv.employee.beneficiary', 'employee_id', string="Beneficiarios", groups="hr.group_hr_user")
    sv_salary_attachment_ids = fields.One2many(
        'sv.salary.attachment', 'employee_id', string="Préstamos",
        groups="om_hr_payroll.group_hr_payroll_user")

    @api.depends('birthday')
    def _compute_sv_age(self):
        today = fields.Date.context_today(self)
        for employee in self:
            employee.sv_age = relativedelta(today, employee.birthday).years if employee.birthday else 0

    @api.model
    def _sv_limpiar_dui(self, vals):
        """El DUI se guarda sin guiones ni espacios: 01234567-8 -> 012345678."""
        if vals.get('sv_dui'):
            vals['sv_dui'] = re.sub(r'[\s-]', '', vals['sv_dui'])
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._sv_limpiar_dui(dict(vals)) for vals in vals_list])

    def write(self, vals):
        return super().write(self._sv_limpiar_dui(dict(vals)))

    @api.onchange('sv_dui')
    def _onchange_sv_dui(self):
        if self.sv_dui:
            self.sv_dui = re.sub(r'[\s-]', '', self.sv_dui)

    def _sv_dui_formateado(self):
        """DUI para los documentos impresos: se guarda sin guion y se muestra 01234567-8."""
        self.ensure_one()
        dui = self.sv_dui or ''
        return '%s-%s' % (dui[:8], dui[8:]) if DUI_PATTERN.match(dui) else dui

    @api.constrains('sv_dui')
    def _check_sv_dui(self):
        for employee in self:
            if employee.sv_dui and not DUI_PATTERN.match(employee.sv_dui):
                raise ValidationError(self.env._(
                    "El DUI de %(employee)s debe tener 9 dígitos, sin guion (ej. 012345678).",
                    employee=employee.name))

    @api.constrains('sv_dui', 'company_id')
    def _check_sv_dui_unico(self):
        """Dos empleados de la misma compañía no pueden tener el mismo DUI (incluye los archivados, para
        que a un empleado que vuelve se le desarchive en vez de crearlo de nuevo). Compara solo los dígitos,
        por si queda algún DUI viejo guardado con guion."""
        for employee in self:
            digitos = re.sub(r'\D', '', employee.sv_dui or '')
            if not digitos:
                continue
            variantes = list({employee.sv_dui, digitos, '%s-%s' % (digitos[:-1], digitos[-1:])})
            otro = self.sudo().with_context(active_test=False).search([
                ('id', '!=', employee.id),
                ('company_id', '=', employee.company_id.id),
                ('sv_dui', 'in', variantes),
            ], limit=1)
            if otro:
                raise ValidationError(self.env._(
                    "El DUI %(dui)s ya está registrado en el empleado %(otro)s%(archivado)s. "
                    "Búsquelo y úselo en vez de crear uno nuevo.",
                    dui=employee.sv_dui, otro=otro.name,
                    archivado=self.env._(" (archivado)") if not otro.active else ''))

    # -------------------------------------------------------------------------
    # Constancias
    # -------------------------------------------------------------------------

    def _sv_salary_certificate_values(self):
        """Salario mensual y descuentos estimados de un mes completo, para la constancia de salario."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        contract = self.contract_id
        payslip = self.env['hr.payslip'].with_context(sv_schedule_pay='monthly').new({
            'employee_id': self.id,
            'contract_id': contract.id,
            'company_id': self.company_id.id,
            'struct_id': self.env.ref('sv_rrhh.structure_regular').id,
            'date_from': today.replace(day=1),
            'date_to': today.replace(day=1) + relativedelta(months=1, days=-1),
        })
        wage = contract.wage
        isss = payslip._sv_isss(wage)
        pension = payslip._sv_pension(wage)
        income_tax = payslip._sv_income_tax(wage - isss - pension)
        payslips_per_month = 2 if contract.schedule_pay == 'semi-monthly' else 1
        attachments = self.sudo().sv_salary_attachment_ids.filtered(lambda a: a.state == 'open')
        attachment_lines = [
            (attachment.sv_institution_id.name or attachment.input_type_id.name,
             attachment.monthly_amount + (attachment.amount_second_half if payslips_per_month == 2 else 0.0))
            for attachment in attachments
        ]
        deductions = isss + pension + income_tax + sum(amount for _name, amount in attachment_lines)
        return {
            'wage': wage,
            'isss': isss,
            'pension': pension,
            'income_tax': income_tax,
            'attachments': attachment_lines,
            'deductions': deductions,
            'net': wage - deductions,
        }

    def _sv_amount_to_words(self, amount):
        return amount_to_words(amount)

    def _sv_format_date(self, value):
        return format_long_date(value)
