"""Cierre de asistencia: RR. HH. revisa la quincena y la aprueba; la nómina toma de aquí sus datos."""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

MONTHS = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre',
          'octubre', 'noviembre', 'diciembre']


def _half_month(day):
    """(primer día, último día) de la quincena calendario de una fecha."""
    if day.day <= 15:
        return day.replace(day=1), day.replace(day=15)
    return day.replace(day=16), day + relativedelta(day=31)


def _next_half_month(half):
    return _half_month(half[1] + timedelta(days=1))


class SvAttendanceClose(models.Model):
    _name = 'sv.attendance.close'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Cierre de asistencia'
    _order = 'date_from desc'

    name = fields.Char(string="Nombre", compute='_compute_name', store=True)
    company_id = fields.Many2one(
        'res.company', string="Compañía", required=True, default=lambda self: self.env.company,
        readonly=True)
    date_from = fields.Date(
        string="Asistencia desde", required=True,
        default=lambda self: self._sv_default_dates()[0],
        help="Primer día de asistencia del cierre: el día siguiente al fin del cierre anterior.")
    date_to = fields.Date(
        string="Fecha de corte", required=True,
        default=lambda self: self._sv_default_dates()[1],
        help="Último día de asistencia del cierre. Muévela según el día de pago de esta quincena (debe ser "
             "antes del día en que RR. HH. aprueba): lo que pase después entra en el cierre siguiente.")
    carryover_text = fields.Char(compute='_compute_name')
    pay_date_from = fields.Date(
        string="Planilla desde", compute='_compute_pay_period', store=True,
        help="Quincena de la planilla en que se aplica este cierre: la de su fecha de corte.")
    pay_date_to = fields.Date(string="Planilla hasta", compute='_compute_pay_period', store=True)
    attendance_period = fields.Char(string="Período de asistencia", compute='_compute_name')
    pay_period = fields.Char(
        string="Se aplica en", compute='_compute_name',
        help="Planilla en la que se descuentan las llegadas tarde y faltas y se pagan las horas extra de este "
             "cierre: la quincena que contiene la fecha de corte.")
    state = fields.Selection([
        ('draft', "Borrador"),
        ('approved', "Aprobado"),
    ], string="Estado", required=True, default='draft', readonly=True, tracking=True)
    approved_by_id = fields.Many2one('res.users', string="Aprobado por", readonly=True)
    line_ids = fields.One2many('sv.attendance.close.line', 'close_id', string="Resumen")
    late_ids = fields.One2many(
        'sv.late.arrival', 'close_id', string="Llegadas tarde", domain=[('minutes', '>', 0)])
    absence_ids = fields.One2many('sv.absence', 'close_id', string="Faltas")
    overtime_ids = fields.One2many(
        'sv.overtime', 'close_id', string="Horas extra",
        domain=['|', ('proposed_hours', '>', 0), ('state', '!=', 'proposed')])
    night_shift_ids = fields.One2many('sv.night.shift', 'close_id', string="Horas nocturnas")
    leave_ids = fields.Many2many('hr.leave', string="Permisos", compute='_compute_leave_ids')
    other_deduction_ids = fields.One2many('sv.other.deduction', 'close_id', string="Otros descuentos")
    currency_id = fields.Many2one(related='company_id.currency_id')
    other_deduction_count = fields.Integer(compute='_compute_counts')
    other_deduction_draft_count = fields.Integer(compute='_compute_counts')
    other_deduction_amount = fields.Monetary(
        string="Otros descuentos aprobados", compute='_compute_counts', currency_field='currency_id')
    late_count = fields.Integer(compute='_compute_counts')
    absence_count = fields.Integer(compute='_compute_counts')
    overtime_pending_count = fields.Integer(string="Horas extra por revisar", compute='_compute_counts')
    night_hours = fields.Float(string="Horas nocturnas del turno", compute='_compute_counts')
    leave_count = fields.Integer(compute='_compute_counts')
    employee_count = fields.Integer(compute='_compute_counts')

    @api.model
    def _sv_default_dates(self, company=None):
        """Fechas de asistencia propuestas para un cierre nuevo.

        El cierre se aplica en la planilla de la quincena de su fecha de corte, que se propone N días
        antes del fin de la quincena (parámetro sv_attendance_cutoff_days) para aprobar antes del
        pago; RR. HH. la mueve en cada cierre según el día de pago. Con un cierre anterior, el nuevo
        empieza el día siguiente a su corte (nunca se salta un día); sin cierres, en la quincena de
        hoy (o la siguiente, si ya pasó su corte).
        """
        company = company or self.env.company
        today = fields.Date.context_today(self)
        cutoff = timedelta(days=self.env['sv.rule.parameter']._get_parameter_from_code(
            'sv_attendance_cutoff_days', today))
        last = self.search([('company_id', '=', company.id)], order='date_to desc', limit=1)
        if last:
            start = last.date_to + timedelta(days=1)
            half = _half_month(start)
            while half[1] - cutoff < start:
                half = _next_half_month(half)
        else:
            half = _half_month(today)
            if today > half[1] - cutoff:
                half = _next_half_month(half)
            start = half[0]
        return start, max(start, half[1] - cutoff)

    @api.model
    def _sv_create_next(self, company):
        """Crea el cierre siguiente de la compañía, si todavía no existe uno abierto."""
        if self.search_count([('company_id', '=', company.id), ('state', '=', 'draft')]):
            return self.browse()
        date_from, date_to = self.with_company(company)._sv_default_dates(company)
        return self.with_company(company).create({
            'company_id': company.id, 'date_from': date_from, 'date_to': date_to})

    def _sv_schedule_reminder(self):
        """Actividad para los responsables de la compañía (Ajustes › Asistencias): revisar y aprobar el cierre
        el día después del corte (antes del pago). Sin responsables no se crea ninguna actividad."""
        for close in self:
            approvers = close.company_id.sudo().sv_attendance_approver_ids.filtered(
                lambda user: user.active and close.company_id in user.company_ids)
            for user in approvers:
                close.activity_schedule(
                    'mail.mail_activity_data_todo',
                    date_deadline=close.date_to + timedelta(days=1),
                    summary=self.env._("Revisa y aprueba la %(name)s", name=close.name),
                    note=self.env._(
                        "La asistencia de este cierre terminó el %(cutoff)s. Revisa las llegadas tarde, faltas y "
                        "horas extra, imprime las acciones de personal y aprueba el cierre antes de pagar la "
                        "planilla del %(pay_from)s al %(pay_to)s.", cutoff=close.date_to.strftime('%d/%m/%Y'),
                        pay_from=close.pay_date_from.strftime('%d/%m/%Y'), pay_to=close.pay_date_to.strftime('%d/%m/%Y')),
                    user_id=user.id)

    @api.model
    def _cron_daily(self):
        """Cada noche: calcula los cierres abiertos (y crea el primero si no hay ninguno)."""
        companies = self.env['hr.contract'].sudo().search([('state', '=', 'open')]).company_id
        for company in companies:
            self.sudo()._sv_create_next(company)
        for close in self.sudo().search([('state', '=', 'draft')]):
            close.action_compute()

    @api.depends('date_to')
    def _compute_pay_period(self):
        for close in self:
            if not close.date_to:
                close.pay_date_from = close.pay_date_to = False
                continue
            half = _half_month(close.date_to)
            for _i in range(self.env['sv.rule.parameter']._get_parameter_from_code(
                    'sv_attendance_pay_offset', close.date_to)):
                half = _next_half_month(half)
            close.pay_date_from, close.pay_date_to = half

    @api.depends('date_from', 'date_to', 'pay_date_from', 'pay_date_to')
    def _compute_name(self):
        for close in self:
            if not close.date_from or not close.date_to:
                close.name = close.attendance_period = close.pay_period = close.carryover_text = False
                continue
            pay_start, pay_end = close.pay_date_from, close.pay_date_to
            close.name = "Planilla %d-%d %s %d" % (
                pay_start.day, pay_end.day, MONTHS[pay_end.month - 1], pay_end.year)
            close.pay_period = "Planilla del %d al %d de %s de %d" % (
                pay_start.day, pay_end.day, MONTHS[pay_end.month - 1], pay_end.year)
            close.carryover_text = False
            if close.date_to < pay_end and pay_start <= close.date_to:
                first = close.date_to + timedelta(days=1)
                close.carryover_text = (
                    "Lo que pase el %d de %s entra en el cierre siguiente." % (first.day, MONTHS[pay_end.month - 1])
                    if first == pay_end else
                    "Lo que pase del %d al %d de %s entra en el cierre siguiente." % (
                        first.day, pay_end.day, MONTHS[pay_end.month - 1])
                    if first.month == pay_end.month else
                    "Lo que pase del %s al %s entra en el cierre siguiente." % (
                        first.strftime('%d/%m/%Y'), pay_end.strftime('%d/%m/%Y')))
            close.attendance_period = "Asistencia del %s al %s" % (
                close.date_from.strftime('%d/%m/%Y'), close.date_to.strftime('%d/%m/%Y'))

    def _compute_leave_ids(self):
        for close in self:
            close.leave_ids = self.env['hr.leave'].search([
                ('employee_id.company_id', '=', close.company_id.id),
                ('state', 'not in', ['refuse', 'cancel']),
                ('request_date_from', '<=', close.date_to),
                ('request_date_to', '>=', close.date_from),
            ]) if close.date_from and close.date_to else False

    def _compute_counts(self):
        for close in self:
            close.late_count = len(close.late_ids)
            close.absence_count = len(close.absence_ids)
            close.overtime_pending_count = len(close.overtime_ids.filtered(lambda o: o.state == 'proposed'))
            close.night_hours = sum(close.night_shift_ids.mapped('hours'))
            close.leave_count = len(close.leave_ids)
            deductions = close.other_deduction_ids.filtered(lambda d: d.state != 'cancel')
            close.other_deduction_count = len(deductions)
            close.other_deduction_draft_count = len(deductions.filtered(lambda d: d.state == 'draft'))
            close.other_deduction_amount = sum(deductions.filtered(lambda d: d.state == 'approved').mapped('amount'))
            close.employee_count = len(close.line_ids)

    @api.constrains('date_from', 'date_to', 'company_id')
    def _check_dates(self):
        for close in self:
            if close.date_to < close.date_from:
                raise ValidationError(self.env._("La fecha 'Hasta' no puede ser anterior a 'Desde'."))
            overlap = self.search([
                ('id', '!=', close.id),
                ('company_id', '=', close.company_id.id),
                ('date_from', '<=', close.date_to),
                ('date_to', '>=', close.date_from),
            ], limit=1)
            if overlap:
                raise ValidationError(self.env._(
                    "Ya existe el cierre %(name)s, que se cruza con estas fechas.", name=overlap.name))
            same_pay = self.search([
                ('id', '!=', close.id),
                ('company_id', '=', close.company_id.id),
                ('pay_date_from', '=', close.pay_date_from),
            ], limit=1)
            if same_pay:
                raise ValidationError(self.env._(
                    "Ya existe un cierre para la %(name)s. Cada planilla tiene un solo cierre.", name=same_pay.name))

    @api.model_create_multi
    def create(self, vals_list):
        closes = super().create(vals_list)
        closes._sv_link_details()
        closes._sv_schedule_reminder()
        return closes

    def write(self, vals):
        if {'date_from', 'date_to'} & vals.keys() and self.filtered(lambda c: c.state == 'approved'):
            raise UserError(self.env._("Un cierre aprobado no se puede cambiar. Pásalo a borrador primero."))
        result = super().write(vals)
        if {'date_from', 'date_to'} & vals.keys():
            self._sv_link_details()
        return result

    def unlink(self):
        for close in self:
            if close.other_deduction_ids and close.state != 'approved':
                raise UserError(self.env._(
                    "Este cierre tiene %s otros descuentos: pásalos a otro cierre en borrador o bórralos primero.",
                    len(close.other_deduction_ids)))
        if self.filtered(lambda c: c.state == 'approved'):
            raise UserError(self.env._("Un cierre aprobado no se puede borrar. Pásalo a borrador primero."))
        return super().unlink()

    # -------------------------------------------------------------------------
    # Acciones
    # -------------------------------------------------------------------------

    def _sv_employees(self):
        """Empleados de la compañía con contrato en el período."""
        self.ensure_one()
        return self.env['hr.contract'].sudo().search([
            ('company_id', '=', self.company_id.id),
            ('state', 'in', ['open', 'close']),
            ('date_start', '<=', self.date_to),
            '|', ('date_end', '=', False), ('date_end', '>=', self.date_from),
        ]).employee_id

    def _sv_detail_models(self):
        return [self.env[name].sudo() for name in ('sv.late.arrival', 'sv.absence', 'sv.overtime', 'sv.night.shift')]

    def _sv_link_details(self):
        """Vincula las llegadas tarde, faltas y horas extra de las fechas del cierre."""
        for close in self:
            for Model in close._sv_detail_models():
                Model.search([('close_id', '=', close.id)])._sv_assign_close()
                Model.search([
                    ('company_id', '=', close.company_id.id),
                    ('date', '>=', close.date_from),
                    ('date', '<=', close.date_to),
                    ('close_id', '!=', close.id),
                ]).write({'close_id': close.id})

    def _sv_update_lines(self, employees):
        """Una línea de resumen por empleado: los del período y los que tienen algo en el cierre."""
        self.ensure_one()
        employees |= (self.late_ids.employee_id | self.absence_ids.employee_id | self.overtime_ids.employee_id
                      | self.night_shift_ids.employee_id
                      | self.other_deduction_ids.filtered(lambda d: d.state != 'cancel').employee_id)
        current = self.line_ids.employee_id
        self.line_ids.filtered(lambda line: line.employee_id not in employees).unlink()
        self.env['sv.attendance.close.line'].create([
            {'close_id': self.id, 'employee_id': employee.id} for employee in employees - current])

    def action_compute(self):
        for close in self:
            if close.state != 'draft':
                raise UserError(self.env._("Solo se calcula un cierre en borrador."))
            employees = close._sv_employees()
            self.env['sv.attendance.engine']._sv_recompute(employees, close.date_from, close.date_to)
            close._sv_link_details()
            close._sv_update_lines(employees)

    def action_approve(self):
        for close in self:
            if close.state != 'draft':
                continue
            if close.date_to >= fields.Date.context_today(self):
                raise UserError(self.env._(
                    "La asistencia de este cierre llega hasta el %(date)s y ese día todavía no termina: "
                    "apruébalo a partir del día siguiente.", date=close.date_to.strftime('%d/%m/%Y')))
            earlier = self.search([
                ('company_id', '=', close.company_id.id),
                ('state', '=', 'draft'),
                ('date_to', '<', close.date_from),
            ], order='date_from', limit=1)
            if earlier:
                raise UserError(self.env._(
                    "Primero aprueba el cierre anterior (%(name)s): los cierres se aprueban en orden.",
                    name=earlier.name))
            drafts = close.other_deduction_ids.filtered(lambda d: d.state == 'draft')
            if drafts:
                raise UserError(self.env._(
                    "Hay otros descuentos en borrador en este cierre. Apruébalos o cancélalos antes de aprobar:\n%s",
                    "\n".join(drafts.mapped('display_name'))))
            if not close.line_ids:
                close.action_compute()
            # horas extra que nadie aprobó: no se pagan
            pending = close.overtime_ids.filtered(lambda o: o.state == 'proposed')
            if pending:
                pending.action_refuse(note=self.env._("No aprobada antes del cierre"), auto=True)
            close._sv_update_lines(close.line_ids.employee_id)
            close.write({'state': 'approved', 'approved_by_id': self.env.user.id})
            close.activity_feedback(['mail.mail_activity_data_todo'])
            # el siguiente cierre se abre solo y se calcula cada noche
            close._sv_create_next(close.company_id)

    def action_draft(self):
        for close in self:
            slips = self.env['hr.payslip'].search([
                ('company_id', '=', close.company_id.id),
                ('state', '=', 'done'),
                ('date_from', '<=', close.date_to),
                ('date_to', '>=', close.date_from),
                ('employee_id', 'in', close.line_ids.employee_id.ids),
            ], limit=1)
            if slips:
                raise UserError(self.env._(
                    "Ya hay nóminas confirmadas en este período (p. ej. %(slip)s): el cierre no puede volver "
                    "a borrador.", slip=slips.display_name))
            close.write({'state': 'draft', 'approved_by_id': False})
            # las que rechazó el cierre (nadie las revisó) vuelven a quedar por revisar
            auto_refused = close.overtime_ids.filtered('auto_refused')
            auto_refused.invalidate_recordset(['locked'])
            auto_refused.action_reset()

    def action_approve_all_overtime(self):
        self.ensure_one()
        self.overtime_ids.filtered(lambda o: o.state == 'proposed').action_approve()

    def action_approve_all_other_deductions(self):
        self.ensure_one()
        self.other_deduction_ids.filtered(lambda d: d.state == 'draft').action_approve()

    def action_view_other_deductions(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sv_asistencia.sv_other_deduction_action')
        action.update({
            'domain': [('close_id', '=', self.id)],
            'context': {'default_close_id': self.id,
                        'search_default_group_department': 1, 'search_default_group_employee': 2},
            'display_name': self.env._("Otros descuentos · %s", self.name),
            'name': self.env._("Otros descuentos · %s", self.name),
        })
        return action

    def _sv_open(self, model, name, domain):
        return {
            'type': 'ir.actions.act_window',
            'name': name,
            'res_model': model,
            'view_mode': 'list',
            'domain': domain,
            'context': {'create': False},
        }

    def action_view_cards(self):
        action = self.env['ir.actions.act_window']._for_xml_id('sv_asistencia.sv_attendance_close_line_action')
        action.update({
            'domain': [('close_id', '=', self.id)],
            'context': {'search_default_with_news': 1, 'search_default_group_department': 1},
            'name': self.name,
        })
        return action

    def _sv_open_list(self, xmlid, domain):
        """Lista completa (con Justificar / Aprobar en bloque) de lo del cierre, agrupada por departamento
        y empleado (el número de search_default_* es el orden de los agrupadores)."""
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(xmlid)
        action.update({
            'domain': domain,
            'context': {'search_default_group_department': 1, 'search_default_group_employee': 2,
                        'create': False},
            'display_name': '%s · %s' % (action['name'], self.name),
        })
        return action

    def action_view_late(self):
        return self._sv_open_list('sv_asistencia.sv_late_arrival_action',
                                  [('close_id', '=', self.id), ('minutes', '>', 0)])

    def action_view_absences(self):
        return self._sv_open_list('sv_asistencia.sv_absence_action', [('close_id', '=', self.id)])

    def action_view_overtime(self):
        action = self._sv_open_list('sv_asistencia.sv_overtime_action', [('id', 'in', self.overtime_ids.ids)])
        if self.overtime_pending_count:
            action['context']['search_default_proposed'] = 1
        return action

    def action_view_night_shift(self):
        return self._sv_open_list('sv_asistencia.sv_night_shift_action', [('close_id', '=', self.id)])

    def action_print_personnel_actions(self):
        self.ensure_one()
        lines = self.line_ids.filtered(lambda line: line._sv_personnel_action_records())
        if not lines:
            raise UserError(self.env._("Este cierre no tiene llegadas tarde ni faltas para imprimir."))
        return self.env.ref('sv_asistencia.action_report_personnel_action_close').report_action(lines)

    def action_view_leaves(self):
        action = self._sv_open('hr.leave', self.env._("Permisos"), [('id', 'in', self.leave_ids.ids)])
        action['view_mode'] = 'list,form'
        # la búsqueda de Ausencias no trae agrupador por departamento
        action['context'] = dict(action['context'], group_by=['department_id', 'employee_id'])
        return action


class SvAttendanceCloseLine(models.Model):
    _name = 'sv.attendance.close.line'
    _description = 'Resumen de asistencia por empleado'
    _order = 'department_id, employee_id'

    close_id = fields.Many2one('sv.attendance.close', string="Cierre", required=True, ondelete='cascade',
                               index=True)
    state = fields.Selection(related='close_id.state')
    employee_id = fields.Many2one('hr.employee', string="Empleado", required=True, ondelete='cascade')
    department_id = fields.Many2one(related='employee_id.department_id', store=True, string="Departamento")
    late_days = fields.Integer(string="Días tarde", compute='_compute_totals')
    late_minutes = fields.Integer(
        string="Minutos tarde", compute='_compute_totals',
        help="Llegadas tarde sin justificar del período.")
    late_deducted_minutes = fields.Integer(
        string="Minutos a descontar", compute='_compute_totals',
        help="Si los minutos tarde no pasan de la gracia (20 en la quincena) no se descuenta nada; "
             "si la pasan se descuentan todos.")
    absence_days = fields.Integer(
        string="Faltas", compute='_compute_totals',
        help="Días sin marcación y sin justificar. Cada uno descuenta un día de salario.")
    overtime_hours = fields.Float(string="Total horas extra", compute='_compute_totals',
                                  help="Horas extra aprobadas (normales y nocturnas): van a la entrada de horas extra.")
    overtime_day_hours = fields.Float(string="Extra normales", compute='_compute_totals',
                                      help="Horas extra aprobadas que no son nocturnas.")
    overtime_night_hours = fields.Float(string="Extra nocturnas", compute='_compute_totals',
                                        help="Parte nocturna de las horas extra aprobadas.")
    night_shift_hours = fields.Float(string="Nocturnas del turno", compute='_compute_totals',
                                     help="Horas marcadas dentro del turno en la franja nocturna (automáticas).")
    night_hours = fields.Float(
        string="Horas nocturnas", compute='_compute_totals',
        help="Nocturnas del turno más la parte nocturna de las horas extra aprobadas: es lo que va a la "
             "entrada de horas nocturnas de la nómina.")
    holiday_hours = fields.Float(string="Horas asueto", compute='_compute_totals',
                                 help="Horas trabajadas en asueto, aprobadas.")
    overtime_pending_hours = fields.Float(string="Horas por revisar", compute='_compute_totals')
    leave_days = fields.Float(string="Días de permiso", compute='_compute_totals', digits=(16, 2),
                              help="Tiempo con ausencias aprobadas en el período (permisos, vacaciones, "
                                   "incapacidades), en días de jornada: un permiso de 4 horas es medio día.")
    currency_id = fields.Many2one(related='close_id.currency_id')
    other_deduction_amount = fields.Monetary(
        string="Otros descuentos", compute='_compute_totals', currency_field='currency_id',
        help="Otros descuentos aprobados del empleado en este cierre.")
    other_deduction_pending_count = fields.Integer(string="Descuentos por aprobar", compute='_compute_totals')
    leave_text = fields.Char(string="Permisos", compute='_compute_totals',
                             help="Tiempo con ausencias aprobadas: días completos y horas de los permisos por horas.")

    # Tarjeta por empleado
    company_id = fields.Many2one(related='close_id.company_id')
    quincena = fields.Char(related='close_id.name', string="Quincena")
    employee_avatar = fields.Binary(related='employee_id.avatar_128')
    job_title = fields.Char(related='employee_id.job_title', string="Puesto")
    late_time_text = fields.Char(string="Tiempo tarde", compute='_compute_totals')
    overtime_text = fields.Char(
        string="Horas extra (h:mm)", compute='_compute_totals',
        help="Horas extra aprobadas más las que están por revisar.")
    overtime_pending_text = fields.Char(string="Horas extra por revisar (h:mm)", compute='_compute_totals')
    night_text = fields.Char(string="Horas nocturnas (h:mm)", compute='_compute_totals')
    late_pending_count = fields.Integer(string="Llegadas por justificar", compute='_compute_totals')
    absence_pending_count = fields.Integer(string="Faltas por justificar", compute='_compute_totals')
    overtime_pending_count = fields.Integer(string="Días de horas extra por revisar", compute='_compute_totals')
    review_status = fields.Selection([
        ('none', "Sin novedades"),
        ('pending', "Por revisar"),
        ('done', "Revisado"),
    ], string="Revisión", compute='_compute_totals', search='_search_review_status')
    late_ids = fields.Many2many('sv.late.arrival', string="Llegadas tarde", compute='_compute_records')
    absence_ids = fields.Many2many('sv.absence', string="Faltas", compute='_compute_records')
    overtime_ids = fields.Many2many('sv.overtime', string="Horas extra", compute='_compute_records')
    night_shift_ids = fields.Many2many('sv.night.shift', string="Horas nocturnas", compute='_compute_records')
    leave_ids = fields.Many2many('hr.leave', string="Permisos", compute='_compute_records')
    other_deduction_ids = fields.Many2many('sv.other.deduction', string="Otros descuentos", compute='_compute_records')

    @api.depends('employee_id', 'close_id.name')
    def _compute_display_name(self):
        for line in self:
            line.display_name = line.employee_id.name or ''

    @staticmethod
    def _sv_days_text(days, hours):
        """(1, 3.83) → '1 día + 3 h 50 min'."""
        parts = []
        if days:
            parts.append(('%g día' if days == 1 else '%g días') % round(days, 2))
        if hours:
            parts.append(SvAttendanceCloseLine._sv_hours_text(hours * 60))
        return ' + '.join(parts) or '0'

    @staticmethod
    def _sv_hours_text(minutes):
        """95 → '1 h 35 min'; 35 → '35 min'; 0 → '0'."""
        minutes = int(round(minutes))
        if not minutes:
            return '0'
        hours, rest = divmod(minutes, 60)
        if not hours:
            return '%d min' % rest
        return '%d h %02d min' % (hours, rest) if rest else '%d h' % hours

    @api.depends('employee_id', 'close_id.date_from', 'close_id.date_to',
                 'close_id.late_ids.state', 'close_id.late_ids.minutes', 'close_id.late_ids.employee_id',
                 'close_id.absence_ids.state', 'close_id.absence_ids.employee_id',
                 'close_id.overtime_ids.state', 'close_id.overtime_ids.approved_hours',
                 'close_id.overtime_ids.proposed_hours', 'close_id.overtime_ids.employee_id',
                 'close_id.night_shift_ids.employee_id',
                 'close_id.other_deduction_ids.state', 'close_id.other_deduction_ids.amount',
                 'close_id.other_deduction_ids.employee_id')
    def _compute_records(self):
        for line in self:
            close, employee = line.close_id, line.employee_id
            line.late_ids = close.late_ids.filtered(lambda r: r.employee_id == employee)
            line.absence_ids = close.absence_ids.filtered(lambda r: r.employee_id == employee)
            line.overtime_ids = close.overtime_ids.filtered(lambda r: r.employee_id == employee)
            line.night_shift_ids = close.night_shift_ids.filtered(lambda r: r.employee_id == employee)
            line.leave_ids = close.leave_ids.filtered(lambda r: r.employee_id == employee)
            line.other_deduction_ids = close.other_deduction_ids.filtered(
                lambda r: r.employee_id == employee and r.state != 'cancel')

    def _search_review_status(self, operator, value):
        if operator not in ('=', '!=', 'in', 'not in'):
            raise NotImplementedError()
        values = [value] if isinstance(value, str) else list(value)
        lines = self.search([]).filtered(lambda line: line.review_status in values)
        return [('id', 'in' if operator in ('=', 'in') else 'not in', lines.ids)]

    def action_open_employee(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.employee_id.name,
            'res_model': 'sv.attendance.close.line',
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self.env.ref('sv_asistencia.sv_attendance_close_line_view_form').id, 'form')],
        }

    def _sv_personnel_action_records(self):
        """Llegadas tarde y faltas del empleado en el cierre (las que van en su acción de personal)."""
        self.ensure_one()
        close = self.close_id
        return (close.late_ids.filtered(lambda r: r.employee_id == self.employee_id),
                close.absence_ids.filtered(lambda r: r.employee_id == self.employee_id)) \
            if close.late_ids.filtered(lambda r: r.employee_id == self.employee_id) \
            or close.absence_ids.filtered(lambda r: r.employee_id == self.employee_id) else False

    def action_print(self):
        self.ensure_one()
        if not self._sv_personnel_action_records():
            raise UserError(self.env._("%s no tiene llegadas tarde ni faltas en este cierre.", self.employee_id.name))
        return self.env.ref('sv_asistencia.action_report_personnel_action_close').report_action(self)

    @api.depends('employee_id', 'close_id.date_from', 'close_id.date_to',
                 'close_id.late_ids.state', 'close_id.late_ids.minutes', 'close_id.late_ids.employee_id',
                 'close_id.absence_ids.state', 'close_id.absence_ids.employee_id',
                 'close_id.overtime_ids.state', 'close_id.overtime_ids.approved_hours',
                 'close_id.overtime_ids.proposed_hours', 'close_id.overtime_ids.employee_id',
                 'close_id.overtime_ids.approved_night_hours',
                 'close_id.night_shift_ids.hours', 'close_id.night_shift_ids.employee_id',
                 'close_id.other_deduction_ids.state', 'close_id.other_deduction_ids.amount',
                 'close_id.other_deduction_ids.employee_id')
    def _compute_totals(self):
        for close in self.close_id:
            lines = self.filtered(lambda line: line.close_id == close)
            grace = self.env['sv.rule.parameter']._get_parameter_from_code('sv_late_grace_minutes', close.date_to)
            if (close.date_to - close.date_from).days + 1 > 16:
                grace *= 2  # cierre mensual
            leaves = close.leave_ids.filtered(lambda leave: leave.state == 'validate')
            for line in lines:
                employee = line.employee_id
                late = close.late_ids.filtered(lambda r: r.employee_id == employee and r.state == 'pending')
                line.late_days = len(late)
                line.late_minutes = sum(late.mapped('minutes'))
                line.late_deducted_minutes = line.late_minutes if line.late_minutes > grace else 0
                line.absence_days = len(close.absence_ids.filtered(
                    lambda r: r.employee_id == employee and r.state == 'pending'))
                overtime = close.overtime_ids.filtered(lambda r: r.employee_id == employee)
                approved = overtime.filtered(lambda r: r.state == 'approved')
                approved_overtime = approved.filtered(lambda r: r.kind == 'overtime')
                line.overtime_hours = sum(approved_overtime.mapped('approved_hours'))
                line.overtime_night_hours = sum(approved_overtime.mapped('approved_night_hours'))
                line.overtime_day_hours = line.overtime_hours - line.overtime_night_hours
                employee_night = close.night_shift_ids.filtered(lambda r: r.employee_id == employee)
                line.night_shift_hours = sum(employee_night.mapped('hours'))
                # lo que va a la nómina: las del turno y la parte nocturna de las extra aprobadas (ambos tipos)
                line.night_hours = line.night_shift_hours + sum(approved.mapped('approved_night_hours'))
                line.night_text = line._sv_hours_text(line.night_hours * 60)
                line.holiday_hours = sum(approved.filtered(lambda r: r.kind == 'holiday').mapped('approved_hours'))
                line.overtime_pending_hours = sum(
                    overtime.filtered(lambda r: r.state == 'proposed').mapped('proposed_hours'))
                full_days = partial_days = leave_hours = 0.0
                for leave in leaves.filtered(lambda leave: leave.employee_id == employee):
                    if leave.request_unit_hours or leave.request_unit_half:
                        # por horas: en días de jornada de ese día (como lo cuenta la nómina)
                        leave_hours += leave.number_of_hours
                        partial_days += leave.number_of_days
                        continue
                    start = max(leave.request_date_from, close.date_from)
                    end = min(leave.request_date_to, close.date_to)
                    total = (leave.request_date_to - leave.request_date_from).days + 1
                    # vacaciones que cruzan el corte: solo la parte de este cierre
                    full_days += leave.number_of_days * ((end - start).days + 1) / total
                line.leave_days = full_days + partial_days
                line.leave_text = line._sv_days_text(full_days, leave_hours)
                employee_late = close.late_ids.filtered(lambda r: r.employee_id == employee)
                employee_absences = close.absence_ids.filtered(lambda r: r.employee_id == employee)
                line.late_time_text = line._sv_hours_text(line.late_minutes)
                line.overtime_text = line._sv_hours_text(
                    (line.overtime_hours + line.holiday_hours + line.overtime_pending_hours) * 60)
                line.overtime_pending_text = line._sv_hours_text(line.overtime_pending_hours * 60)
                deductions = close.other_deduction_ids.filtered(
                    lambda r: r.employee_id == employee and r.state != 'cancel')
                line.other_deduction_amount = sum(deductions.filtered(lambda r: r.state == 'approved').mapped('amount'))
                line.other_deduction_pending_count = len(deductions.filtered(lambda r: r.state == 'draft'))
                line.late_pending_count = len(late)
                line.absence_pending_count = line.absence_days
                line.overtime_pending_count = len(overtime.filtered(lambda r: r.state == 'proposed'))
                if (line.late_pending_count or line.absence_pending_count or line.overtime_pending_count
                        or line.other_deduction_pending_count):
                    line.review_status = 'pending'
                elif employee_late or employee_absences or overtime or employee_night or deductions:
                    line.review_status = 'done'
                else:
                    line.review_status = 'none'
