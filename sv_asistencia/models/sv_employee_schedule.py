"""Horario programado: en un período, el turno del empleado reemplaza al de su contrato."""
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError

# mismos valores que resource.calendar.attendance.dayofweek (0 = lunes, como date.weekday())
WEEKDAYS = [
    ('0', "Lunes"),
    ('1', "Martes"),
    ('2', "Miércoles"),
    ('3', "Jueves"),
    ('4', "Viernes"),
    ('5', "Sábado"),
    ('6', "Domingo"),
]


class SvEmployeeSchedule(models.Model):
    _name = 'sv.employee.schedule'
    _description = 'Horario programado'
    _order = 'date_from desc, employee_id'
    _rec_name = 'employee_id'

    employee_id = fields.Many2one(
        'hr.employee', string="Empleado", required=True, index=True, ondelete='cascade')
    department_id = fields.Many2one(related='employee_id.department_id', store=True, string="Departamento")
    company_id = fields.Many2one(related='employee_id.company_id', store=True, string="Compañía")
    date_from = fields.Date(string="Desde", required=True)
    date_to = fields.Date(string="Hasta", required=True)
    resource_calendar_id = fields.Many2one(
        'resource.calendar', string="Turno", required=True, ondelete='restrict',
        help="Horario de trabajo que tiene el empleado en estas fechas, en lugar del de su contrato.")
    rest_dayofweek = fields.Selection(
        WEEKDAYS, string="Día de descanso",
        help="Día de la semana que el empleado descansa en estas fechas aunque su turno trabaje ese día: "
             "no se esperan marcaciones (no hay falta ni llegada tarde) y lo que trabaje ese día se "
             "propone como horas extra. Vacío: descansa los días que el turno no trabaja.")
    note = fields.Char(string="Nota")

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for schedule in self:
            if schedule.date_to < schedule.date_from:
                raise ValidationError(self.env._(
                    "La fecha 'Hasta' no puede ser anterior a 'Desde' (%(employee)s).",
                    employee=schedule.employee_id.name))

    @api.constrains('employee_id', 'date_from', 'date_to')
    def _check_overlap(self):
        for schedule in self:
            overlap = self.search([
                ('id', '!=', schedule.id),
                ('employee_id', '=', schedule.employee_id.id),
                ('date_from', '<=', schedule.date_to),
                ('date_to', '>=', schedule.date_from),
            ], limit=1)
            if overlap:
                raise ValidationError(self.env._(
                    "%(employee)s ya tiene el turno %(calendar)s del %(start)s al %(end)s. "
                    "Cambia esas fechas o usa el asistente Programar horarios, que reemplaza lo anterior.",
                    employee=schedule.employee_id.name, calendar=overlap.resource_calendar_id.name,
                    start=overlap.date_from.strftime('%d/%m/%Y'), end=overlap.date_to.strftime('%d/%m/%Y')))

    # -------------------------------------------------------------------------
    # Recalcular las llegadas tarde de las fechas que cambian
    # -------------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        schedules = super().create(vals_list)
        schedules._sv_recompute_late_arrivals()
        return schedules

    def write(self, vals):
        before = self._sv_ranges()
        result = super().write(vals)
        if {'employee_id', 'date_from', 'date_to', 'resource_calendar_id', 'rest_dayofweek'} & vals.keys():
            self.env['sv.attendance.engine']._sv_recompute_ranges(before + self._sv_ranges())
        return result

    def unlink(self):
        ranges = self._sv_ranges()
        result = super().unlink()
        self.env['sv.attendance.engine']._sv_recompute_ranges(ranges)
        return result

    def _sv_ranges(self):
        return [(schedule.employee_id, schedule.date_from, schedule.date_to) for schedule in self]

    def _sv_recompute_late_arrivals(self):
        self.env['sv.attendance.engine']._sv_recompute_ranges(self._sv_ranges())

    # -------------------------------------------------------------------------
    # Turno de un día
    # -------------------------------------------------------------------------

    @api.model
    def _sv_get_calendar(self, employee, day, schedules=None):
        """Turno del empleado ese día: el programado y si no hay, el del contrato vigente.

        False si ese día el empleado no tiene contrato vigente.
        """
        return self._sv_get_day(employee, day, schedules)[0]

    @api.model
    def _sv_get_day(self, employee, day, schedules=None):
        """(turno, es_descanso) del empleado ese día.

        El turno es el programado y si no hay, el del contrato vigente (vacío sin contrato vigente).
        es_descanso: ese día es el día de descanso elegido en la programación.
        """
        if schedules is None:
            schedules = self.search([
                ('employee_id', '=', employee.id), ('date_from', '<=', day), ('date_to', '>=', day)])
        schedule = schedules.filtered(lambda s: s.employee_id == employee and s.date_from <= day <= s.date_to)[:1]
        contract = employee.sudo()._get_contracts(day, day, states=['open', 'close'])[:1]
        if not contract:
            return self.env['resource.calendar'], False
        if schedule:
            return schedule.resource_calendar_id, schedule.rest_dayofweek == str(day.weekday())
        return contract.resource_calendar_id or employee.resource_calendar_id, False

    @api.model
    def _sv_clear_range(self, employees, date_from, date_to):
        """Quita lo programado entre dos fechas: recorta, parte o borra las filas que se cruzan."""
        one_day = timedelta(days=1)
        overlapping = self.search([
            ('employee_id', 'in', employees.ids),
            ('date_from', '<=', date_to),
            ('date_to', '>=', date_from),
        ])
        to_delete = self.browse()
        for schedule in overlapping:
            if schedule.date_from < date_from and schedule.date_to > date_to:
                tail_end = schedule.date_to
                schedule.date_to = date_from - one_day
                schedule.copy({'date_from': date_to + one_day, 'date_to': tail_end})
            elif schedule.date_from < date_from:
                schedule.date_to = date_from - one_day
            elif schedule.date_to > date_to:
                schedule.date_from = date_to + one_day
            else:
                to_delete |= schedule
        to_delete.unlink()
