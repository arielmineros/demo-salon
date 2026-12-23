"""Otros descuentos: cobros al empleado (faltante de caja, daño, uniforme...) que entran a la nómina de la quincena del cierre."""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class SvOtherDeductionType(models.Model):
    _name = 'sv.other.deduction.type'
    _description = 'Tipo de otro descuento'
    _order = 'sequence, id'

    name = fields.Char(string="Tipo", required=True)
    sequence = fields.Integer(string="Secuencia", default=10)
    active = fields.Boolean(string="Activo", default=True)


class SvOtherDeduction(models.Model):
    _name = 'sv.other.deduction'
    _inherit = ['mail.thread']
    _description = 'Otro descuento'
    _order = 'date desc, id desc'

    close_id = fields.Many2one(
        'sv.attendance.close', string="Cierre", required=True, index=True, ondelete='restrict', tracking=True,
        domain=[('state', '=', 'draft')],
        default=lambda self: self._sv_default_close(),
        help="Quincena en la que se descuenta. Por defecto el cierre abierto más antiguo; solo se puede elegir "
             "un cierre en borrador.")
    company_id = fields.Many2one(related='close_id.company_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    employee_id = fields.Many2one(
        'hr.employee', string="Empleado", required=True, index=True, tracking=True,
        domain="[('company_id', '=', company_id)]")
    department_id = fields.Many2one(related='employee_id.department_id', store=True, string="Departamento")
    date = fields.Date(
        string="Fecha del hecho", required=True, default=lambda self: fields.Date.context_today(self),
        tracking=True, help="Cuándo ocurrió. Es informativa: el cierre se elige aparte.")
    type_id = fields.Many2one(
        'sv.other.deduction.type', string="Tipo", required=True, tracking=True, ondelete='restrict')
    name = fields.Char(string="Motivo", required=True, tracking=True,
                       help="Por ejemplo: Faltante en caja 2, turno tarde.")
    amount = fields.Monetary(string="Monto", required=True, tracking=True, currency_field='currency_id')
    attachment_ids = fields.Many2many(
        'ir.attachment', 'sv_other_deduction_ir_attachment_rel', 'deduction_id', 'attachment_id',
        string="Respaldo", help="Cuadre de caja firmado u otro documento")
    state = fields.Selection([
        ('draft', "Borrador"),
        ('approved', "Aprobado"),
        ('cancel', "Cancelado"),
    ], string="Estado", default='draft', required=True, readonly=True, tracking=True)
    approved_by_id = fields.Many2one('res.users', string="Aprobado por", readonly=True)
    locked = fields.Boolean(compute='_compute_locked')

    @api.model
    def _sv_default_close(self):
        return self.env['sv.attendance.close'].search([
            ('company_id', '=', self.env.company.id), ('state', '=', 'draft')], order='date_from asc', limit=1)

    @api.depends('close_id.state')
    def _compute_locked(self):
        for deduction in self:
            deduction.locked = deduction.close_id.state == 'approved'

    @api.depends('employee_id', 'type_id', 'amount')
    def _compute_display_name(self):
        for deduction in self:
            deduction.display_name = "%s · %s · $%.2f" % (
                deduction.employee_id.name or '', deduction.type_id.name or '', deduction.amount or 0.0)

    @api.constrains('amount')
    def _check_amount(self):
        for deduction in self:
            if deduction.amount <= 0:
                raise ValidationError(self.env._("El monto debe ser mayor que cero."))

    @api.constrains('employee_id', 'close_id')
    def _check_company(self):
        for deduction in self:
            if deduction.employee_id.company_id != deduction.close_id.company_id:
                raise ValidationError(self.env._(
                    "El empleado %(employee)s no es de la compañía del cierre %(close)s.",
                    employee=deduction.employee_id.name, close=deduction.close_id.name))

    def _sv_payslip_name(self):
        """Nombre que sale en el recibo: «Faltante de caja 10/12»."""
        self.ensure_one()
        return "%s %s" % (self.type_id.name, self.date.strftime('%d/%m'))

    # -------------------------------------------------------------------------
    # Bloqueo con el cierre aprobado
    # -------------------------------------------------------------------------

    def _sv_check_unlocked(self, closes=None):
        closes = (closes or self.env['sv.attendance.close']) | self.close_id
        approved = closes.filtered(lambda close: close.state == 'approved')
        if approved:
            raise UserError(self.env._(
                "Este descuento está en un cierre aprobado (%s) y ya no se puede cambiar. "
                "Pasa el cierre a borrador primero.", approved[0].name))

    @api.model_create_multi
    def create(self, vals_list):
        closes = self.env['sv.attendance.close'].browse([vals['close_id'] for vals in vals_list if vals.get('close_id')])
        self._sv_check_unlocked(closes)
        return super().create(vals_list)

    def write(self, vals):
        self._sv_check_unlocked(self.env['sv.attendance.close'].browse(vals['close_id'])
                                if vals.get('close_id') else None)
        return super().write(vals)

    def unlink(self):
        self._sv_check_unlocked()
        if self.filtered(lambda d: d.state not in ('draft', 'cancel')):
            raise UserError(self.env._("Solo se borran descuentos en borrador o cancelados; cancélalo primero."))
        return super().unlink()

    # -------------------------------------------------------------------------
    # Acciones
    # -------------------------------------------------------------------------

    def action_approve(self):
        self._sv_check_unlocked()
        self.filtered(lambda d: d.state == 'draft').write({'state': 'approved', 'approved_by_id': self.env.user.id})

    def action_cancel(self):
        self._sv_check_unlocked()
        self.filtered(lambda d: d.state in ('draft', 'approved')).write({'state': 'cancel'})

    def action_draft(self):
        self._sv_check_unlocked()
        self.filtered(lambda d: d.state in ('approved', 'cancel')).write(
            {'state': 'draft', 'approved_by_id': False})
