"""Llegadas tarde y faltas: una fila por empleado y día.

Se justifican con un permiso de Ausencias (hr.leave): el permiso cubre el tiempo de la llegada tarde
o el día de la falta, y el registro queda "Justificada" con el permiso enlazado. Un permiso registrado
directamente en Ausencias también las justifica, y si se rechaza vuelven a "Sin justificar".
"""
from odoo import api, fields, models
from odoo.exceptions import UserError


class SvJustifiableMixin(models.AbstractModel):
    _name = 'sv.attendance.justifiable'
    _inherit = 'sv.attendance.detail'
    _description = 'Detalle de asistencia justificable'
    _sv_user_fields = ('state', 'leave_id')

    state = fields.Selection([
        ('pending', "Sin justificar"),
        ('justified', "Justificada"),
    ], string="Estado", required=True, default='pending', readonly=True, tracking=True, index=True)
    leave_id = fields.Many2one(
        'hr.leave', string="Permiso", readonly=True, ondelete='set null', tracking=True,
        help="Permiso de Ausencias que justifica este día.")
    leave_type_id = fields.Many2one(related='leave_id.holiday_status_id', string="Tipo de permiso")
    justification = fields.Char(related='leave_id.private_name', string="Motivo")

    @api.model
    def _sv_sync(self, record, values, leave):
        """Además del cálculo, el estado sale de los permisos aprobados del día.

        - Sigue habiendo retraso o falta: queda (o vuelve a) "Sin justificar".
        - Ya no lo hay y hay un permiso ese día: "Justificada" con ese permiso (se guarda el tiempo
          original, para el historial y la acción de personal).
        - Ya no lo hay y no hay permiso: se borra.
        """
        if values:
            if record:
                if record.state == 'justified':
                    values = dict(values, state='pending', leave_id=False)
                record._sv_write_computed(values)
                return None, self.browse()
            return values, self.browse()
        if record and leave:
            record._sv_write_computed({'state': 'justified', 'leave_id': leave.id})
            return None, self.browse()
        return None, record

    def action_justify(self):
        """Abre la ventana para justificar con un permiso."""
        records = self.filtered(lambda r: r.state == 'pending')
        if not records:
            raise UserError(self.env._("Elige al menos un registro sin justificar."))
        records._sv_check_not_locked()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Justificar"),
            'res_model': 'sv.attendance.justify',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_late_ids' if self._name == 'sv.late.arrival' else 'default_absence_ids': records.ids,
            },
        }

    def action_unjustify(self):
        """Quita la justificación: rechaza el permiso en Ausencias y el registro vuelve a contar."""
        if not self.filtered(lambda r: r.state == 'justified'):
            raise UserError(self.env._("Ninguno de los días elegidos está justificado."))
        self._sv_check_not_locked()
        leaves = self.leave_id.filtered(lambda leave: leave.state in ('confirm', 'validate1', 'validate'))
        if leaves:
            leaves.action_refuse()
        for record in self.filtered(lambda r: r.state == 'justified'):
            record.with_context(sv_engine=True).write({'state': 'pending', 'leave_id': False})
        self.env['sv.attendance.engine']._sv_recompute_ranges(
            [(record.employee_id, record.date, record.date) for record in self])

    def action_open_leave(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'hr.leave',
            'res_id': self.leave_id.id,
            'view_mode': 'form',
        }

    def action_print_personnel_action(self):
        return self.env.ref('sv_asistencia.action_report_personnel_action').report_action(self)


class SvLateArrival(models.Model):
    _name = 'sv.late.arrival'
    _inherit = 'sv.attendance.justifiable'
    _description = 'Llegada tarde'

    scheduled_start = fields.Datetime(string="Entrada del turno", readonly=True)
    check_in = fields.Datetime(string="Marcó entrada", readonly=True)
    minutes = fields.Integer(string="Minutos tarde", readonly=True, aggregator='sum')
    late_hours = fields.Float(
        string="Tiempo tarde", compute='_compute_late_hours', store=True, aggregator='sum',
        help="Tiempo de la llegada tarde en horas y minutos (0:14 = 14 minutos).")

    @api.depends('minutes')
    def _compute_late_hours(self):
        for record in self:
            record.late_hours = record.minutes / 60

    _sql_constraints = [
        ('sv_late_arrival_employee_date_unique', 'unique(employee_id, date)',
         "Ya hay una llegada tarde de ese empleado ese día."),
    ]

    @api.depends('employee_id', 'date', 'minutes')
    def _compute_display_name(self):
        for record in self:
            record.display_name = "%s · %s · %s min" % (
                record.employee_id.name or '', record.date and record.date.strftime('%d/%m/%Y') or '',
                record.minutes)


class SvAbsence(models.Model):
    _name = 'sv.absence'
    _inherit = 'sv.attendance.justifiable'
    _description = 'Falta'

    scheduled_hours = fields.Float(
        string="Horas del turno", readonly=True, aggregator='sum',
        help="Horas que tenía el turno ese día. La falta descuenta un día de salario.")

    _sql_constraints = [
        ('sv_absence_employee_date_unique', 'unique(employee_id, date)',
         "Ya hay una falta de ese empleado ese día."),
    ]

    @api.depends('employee_id', 'date')
    def _compute_display_name(self):
        for record in self:
            record.display_name = "%s · %s" % (
                record.employee_id.name or '', record.date and record.date.strftime('%d/%m/%Y') or '')
