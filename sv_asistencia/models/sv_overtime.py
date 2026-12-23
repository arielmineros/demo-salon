"""Horas extra: el tiempo marcado fuera del turno, que RR. HH. aprueba o rechaza."""
from odoo import api, fields, models
from odoo.exceptions import UserError


class SvOvertime(models.Model):
    _name = 'sv.overtime'
    _inherit = 'sv.attendance.detail'
    _description = 'Horas extra'
    _sv_user_fields = ('approved_hours', 'approved_night_hours', 'state', 'note', 'approved_by_id', 'auto_refused')

    kind = fields.Selection([
        ('overtime', "Horas extra"),
        ('holiday', "Horas asueto"),
    ], string="Tipo", required=True, default='overtime', readonly=True,
        help="Las horas trabajadas en un asueto se pagan como horas asueto.")
    check_in = fields.Datetime(string="Entrada", readonly=True)
    check_out = fields.Datetime(string="Salida", readonly=True)
    proposed_hours = fields.Float(
        string="Después del turno", readonly=True, aggregator='sum',
        help="Tiempo marcado después de la salida del turno (en un día libre o asueto, todo lo trabajado).")
    proposed_night_hours = fields.Float(
        string="Nocturnas", readonly=True, aggregator='sum',
        help="Parte de las horas después del turno que cae en la franja nocturna (parámetro sv_night_hours). "
             "Solo cuenta si el empleado tiene marcado 'Aplicar horas nocturnas'; si no, todo es hora normal.")
    proposed_day_hours = fields.Float(
        string="Normales", compute='_compute_day_hours', store=True, aggregator='sum',
        help="Horas después del turno fuera de la franja nocturna.")
    approved_hours = fields.Float(
        string="Horas aprobadas", aggregator='sum', readonly=True, tracking=True,
        help="Total de horas que se pagan como horas extra (normales y nocturnas).")
    approved_night_hours = fields.Float(
        string="Nocturnas aprobadas", aggregator='sum', readonly=True, tracking=True,
        help="Parte de las horas aprobadas que es nocturna: además se paga el recargo de horas nocturnas.")
    approved_day_hours = fields.Float(
        string="Normales aprobadas", compute='_compute_day_hours', store=True, aggregator='sum',
        help="Horas aprobadas fuera de la franja nocturna.")
    state = fields.Selection([
        ('proposed', "Por revisar"),
        ('approved', "Aprobadas"),
        ('refused', "Rechazadas"),
    ], string="Estado", required=True, default='proposed', readonly=True, tracking=True, index=True)
    approved_by_id = fields.Many2one('res.users', string="Revisadas por", readonly=True)
    note = fields.Char(string="Comentario", readonly=True, tracking=True)
    auto_refused = fields.Boolean(
        string="Rechazada por el cierre", readonly=True,
        help="Nadie la revisó antes de aprobar el cierre. Si el cierre vuelve a borrador, vuelve a quedar por revisar.")

    _sql_constraints = [
        ('sv_overtime_employee_date_unique', 'unique(employee_id, date)',
         "Ya hay horas extra de ese empleado ese día."),
    ]

    @api.depends('proposed_hours', 'proposed_night_hours', 'approved_hours', 'approved_night_hours')
    def _compute_day_hours(self):
        for record in self:
            record.proposed_day_hours = record.proposed_hours - record.proposed_night_hours
            record.approved_day_hours = record.approved_hours - record.approved_night_hours

    @api.depends('employee_id', 'date', 'proposed_hours')
    def _compute_display_name(self):
        for record in self:
            record.display_name = "%s · %s" % (
                record.employee_id.name or '', record.date and record.date.strftime('%d/%m/%Y') or '')

    @api.model
    def _sv_sync(self, record, values, leave):
        """Las horas ya revisadas se guardan aunque el día deje de generarlas."""
        if not values and record and record.state != 'proposed':
            record._sv_write_computed({'proposed_hours': 0.0, 'proposed_night_hours': 0.0})
            return None, self.browse()
        return super()._sv_sync(record, values, leave)

    def _sv_open_review(self, mode):
        records = self.filtered(lambda r: r.state == 'proposed')
        if not records:
            raise UserError(self.env._("Elige al menos un día con horas extra por revisar."))
        records._sv_check_not_locked()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Aprobar horas extra") if mode == 'approve' else self.env._("Rechazar horas extra"),
            'res_model': 'sv.overtime.review',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_mode': mode, 'default_overtime_ids': records.ids},
        }

    def action_review_approve(self):
        return self._sv_open_review('approve')

    def action_review_refuse(self):
        return self._sv_open_review('refuse')

    def action_approve(self, hours=None, night_hours=None, note=None):
        """Aprueba; sin horas indicadas se aprueban todas las que están fuera del turno.

        `hours` es el total a pagar (normales y nocturnas) y `night_hours` la parte nocturna.
        """
        self._sv_check_not_locked()
        for overtime in self:
            if hours is None:
                approved = overtime.approved_hours or overtime.proposed_hours
                approved_night = overtime.approved_night_hours if overtime.approved_hours \
                    else overtime.proposed_night_hours
            else:
                approved = hours
                approved_night = night_hours if night_hours is not None else min(overtime.proposed_night_hours, hours)
            if approved <= 0:
                raise UserError(self.env._(
                    "%(employee)s no tiene horas para aprobar el %(date)s.",
                    employee=overtime.employee_id.name, date=overtime.date.strftime('%d/%m/%Y')))
            if approved_night < 0 or approved_night > approved + 0.001:
                raise UserError(self.env._(
                    "%(employee)s: las horas nocturnas del %(date)s deben estar entre 0 y el total aprobado.",
                    employee=overtime.employee_id.name, date=overtime.date.strftime('%d/%m/%Y')))
            values = {'state': 'approved', 'approved_hours': approved, 'approved_night_hours': approved_night,
                      'approved_by_id': self.env.user.id, 'auto_refused': False}
            if note is not None:
                values['note'] = note
            overtime.write(values)

    def action_refuse(self, note=None, auto=False):
        self._sv_check_not_locked()
        values = {'state': 'refused', 'approved_hours': 0.0, 'approved_night_hours': 0.0, 'approved_by_id': self.env.user.id,
                  'auto_refused': auto}
        if note is not None:
            values['note'] = note
        self.write(values)

    def action_reset(self):
        self._sv_check_not_locked()
        self.write({'state': 'proposed', 'approved_hours': 0.0, 'approved_night_hours': 0.0, 'approved_by_id': False, 'note': False,
                    'auto_refused': False})
