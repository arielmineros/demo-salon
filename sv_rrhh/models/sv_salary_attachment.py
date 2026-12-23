"""Préstamos del empleado: FSV, bancos, Procuraduría, préstamos a empleados, otros descuentos.

Como la lista "Prestamos" del empleado en el Odoo 14 de Biggest (institución, Quincena1, Quincena2,
fecha de terminación y saldo), en la pestaña Préstamos del empleado. Cada préstamo vigente agrega una
línea de entrada (con el código del tipo de su institución) a las nóminas ordinarias y de vacaciones;
las reglas salariales la descuentan. Con un monto total, el saldo baja solo con las nóminas
confirmadas y el préstamo se cierra al terminar de pagarse.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class SvSalaryAttachment(models.Model):
    _name = 'sv.salary.attachment'
    _description = 'Retención de salario'
    _inherit = ['mail.thread']
    _order = 'state, date_start desc, id desc'

    name = fields.Char(string="Descripción", tracking=True,
                       help="Texto de la línea en el recibo. Si se deja vacío se usa la institución.")
    employee_id = fields.Many2one('hr.employee', string="Empleado", required=True, index=True, tracking=True)
    company_id = fields.Many2one(related='employee_id.company_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    input_type_id = fields.Many2one(
        'sv.payslip.input.type', string="Tipo", required=True, tracking=True,
        compute='_compute_input_type_id', store=True, readonly=False, precompute=True,
        domain=[('available_in_attachments', '=', True)],
        help="Sale de la institución (Configuración > El Salvador > Instituciones financieras).")
    sv_institution_id = fields.Many2one(
        'sv.financial.institution', string="Institución", tracking=True,
        help="Banco o institución acreedora (FSV, bancos, cooperativas...).")
    monthly_amount = fields.Monetary(
        string="Quincena 1", tracking=True,
        help="Se descuenta en la 1.ª quincena (\"Quincena1\" del Odoo 14). En planilla mensual, cada mes.")
    amount_second_half = fields.Monetary(
        string="Quincena 2", tracking=True,
        help="Se descuenta en la 2.ª quincena (\"Quincena2\" del Odoo 14). En cero no descuenta en la 2.ª.")
    date_start = fields.Date(string="Fecha de inicio", required=True, default=fields.Date.context_today, tracking=True)
    date_end = fields.Date(string="Fecha de terminación", tracking=True, help="Vacío: sin fecha de terminación.")
    total_amount = fields.Monetary(
        string="Monto total", tracking=True,
        help="Monto del préstamo: el saldo baja solo con cada nómina confirmada y al llegar a cero "
             "deja de descontarse. Vacío o cero: sin límite.")
    paid_amount = fields.Monetary(string="Pagado", compute='_compute_paid_amount')
    remaining_amount = fields.Monetary(string="Saldo", compute='_compute_paid_amount')
    input_line_ids = fields.One2many('hr.payslip.input', 'sv_attachment_id', string="Líneas de nómina")
    state = fields.Selection(
        [('open', 'En curso'), ('close', 'Completada'), ('cancel', 'Cancelada')],
        string="Estado", default='open', required=True, tracking=True)

    @api.depends('input_line_ids.amount', 'input_line_ids.payslip_id.state', 'total_amount')
    def _compute_paid_amount(self):
        for attachment in self:
            paid = 0.0
            for line in attachment.input_line_ids.filtered(lambda line: line.payslip_id.state == 'done'):
                paid += -line.amount if line.payslip_id.credit_note else line.amount
            attachment.paid_amount = paid
            attachment.remaining_amount = max(attachment.total_amount - paid, 0.0) if attachment.total_amount else 0.0

    @api.depends('sv_institution_id')
    def _compute_input_type_id(self):
        for attachment in self:
            if attachment.sv_institution_id.input_type_id:
                attachment.input_type_id = attachment.sv_institution_id.input_type_id

    @api.constrains('monthly_amount', 'amount_second_half', 'total_amount', 'date_start', 'date_end')
    def _check_amounts(self):
        for attachment in self:
            # Cuotas en cero se permiten (como en el Odoo 14: el préstamo queda registrado y no descuenta)
            if attachment.monthly_amount < 0 or attachment.amount_second_half < 0:
                raise ValidationError(self.env._(
                    "Las cuotas del préstamo de %(employee)s no pueden ser negativas.",
                    employee=attachment.employee_id.name))
            if attachment.total_amount < 0:
                raise ValidationError(self.env._("El monto total no puede ser negativo."))
            if attachment.date_end and attachment.date_end < attachment.date_start:
                raise ValidationError(self.env._("La fecha de fin no puede ser anterior a la de inicio."))

    @api.depends('name', 'input_type_id', 'sv_institution_id', 'employee_id')
    def _compute_display_name(self):
        for attachment in self:
            attachment.display_name = "%s - %s" % (
                attachment.employee_id.name or '', attachment._sv_line_name() or '')

    def _sv_line_name(self):
        self.ensure_one()
        return self.name or self.sv_institution_id.name or self.input_type_id.name

    def _sv_amount_for_payslip(self, date_from=None):
        """Monto a descontar en la nómina que inicia en date_from: Quincena1 o Quincena2, como en el
        Odoo 14 (no más que el saldo si hay monto total)."""
        self.ensure_one()
        amount = self.amount_second_half if date_from and date_from.day > 15 else self.monthly_amount
        if not self.total_amount:
            return amount
        return min(amount, self.remaining_amount)

    @api.model
    def _sv_get_payslip_attachments(self, employee, date_from, date_to):
        return self.search([
            ('employee_id', '=', employee.id),
            ('state', '=', 'open'),
            ('date_start', '<=', date_to),
            '|', ('date_end', '=', False), ('date_end', '>=', date_from),
        ])

    def _sv_close_if_paid(self):
        for attachment in self.filtered(lambda a: a.state == 'open' and a.total_amount):
            if attachment.currency_id.compare_amounts(attachment.paid_amount, attachment.total_amount) >= 0:
                attachment.state = 'close'

    def action_close(self):
        self.write({'state': 'close'})

    def action_cancel(self):
        self.write({'state': 'cancel'})

    def action_open(self):
        self.write({'state': 'open'})
