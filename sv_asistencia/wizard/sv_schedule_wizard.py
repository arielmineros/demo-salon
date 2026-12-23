"""Asistente Programar horarios: un turno o una rotación, y el día de descanso de cada empleado."""
from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

from ..models.sv_employee_schedule import WEEKDAYS

# lo usual: se programa cada dos semanas, de lunes a domingo
DEFAULT_WEEKS = 2


def _next_monday(today):
    return today + timedelta(days=-today.weekday() % 7)


class SvScheduleWizard(models.TransientModel):
    _name = 'sv.schedule.wizard'
    _description = 'Programar horarios'

    department_id = fields.Many2one(
        'hr.department', string="Departamento",
        help="Agrega a la lista los empleados de este departamento.")
    employee_line_ids = fields.One2many(
        'sv.schedule.wizard.employee', 'wizard_id', string="Empleados")
    rest_dayofweek = fields.Selection(
        WEEKDAYS, string="Descanso de todos",
        help="Pone este día de descanso a todos los empleados de la lista; después se puede cambiar el de cada uno.")
    date_from = fields.Date(
        string="Desde", required=True,
        default=lambda self: _next_monday(fields.Date.context_today(self)))
    date_to = fields.Date(
        string="Hasta", required=True,
        default=lambda self: _next_monday(fields.Date.context_today(self)) + timedelta(days=7 * DEFAULT_WEEKS - 1))
    mode = fields.Selection([
        ('single', "Un turno"),
        ('rotation', "Rotación"),
    ], string="Tipo", required=True, default='single')
    resource_calendar_id = fields.Many2one('resource.calendar', string="Turno")
    line_ids = fields.One2many('sv.schedule.wizard.line', 'wizard_id', string="Turnos de la rotación")
    weeks = fields.Integer(
        string="Cambia cada (semanas)", default=DEFAULT_WEEKS,
        help="Cada cuántas semanas pasa al siguiente turno de la rotación. "
             "La rotación empieza el día 'Desde', por eso conviene que sea lunes.")

    @api.onchange('department_id')
    def _onchange_department_id(self):
        if self.department_id:
            listed = self.employee_line_ids.employee_id
            employees = self.env['hr.employee'].search([
                ('department_id', '=', self.department_id.id), ('id', 'not in', listed.ids)])
            Line = self.env['sv.schedule.wizard.employee']
            self.employee_line_ids = [
                Command.create({'employee_id': employee.id,
                                'rest_dayofweek': self.rest_dayofweek or Line._sv_last_rest_day(employee)})
                for employee in employees]

    @api.onchange('rest_dayofweek')
    def _onchange_rest_dayofweek(self):
        if self.rest_dayofweek:
            for line in self.employee_line_ids:
                line.rest_dayofweek = self.rest_dayofweek

    def _sv_blocks(self):
        """[(desde, hasta, turno)] del rango, según el tipo."""
        self.ensure_one()
        if self.date_to < self.date_from:
            raise UserError(self.env._("La fecha 'Hasta' no puede ser anterior a 'Desde'."))
        if self.mode == 'single':
            if not self.resource_calendar_id:
                raise UserError(self.env._("Elige el turno."))
            return [(self.date_from, self.date_to, self.resource_calendar_id)]
        lines = self.line_ids.sorted('sequence')
        if len(lines) < 2 or not all(lines.mapped('resource_calendar_id')):
            raise UserError(self.env._("Una rotación necesita al menos dos turnos."))
        if self.weeks < 1:
            raise UserError(self.env._("La rotación debe cambiar cada 1 semana o más."))
        blocks = []
        start = self.date_from
        index = 0
        while start <= self.date_to:
            end = min(start + timedelta(days=7 * self.weeks - 1), self.date_to)
            blocks.append((start, end, lines[index % len(lines)].resource_calendar_id))
            index += 1
            start = end + timedelta(days=1)
        return blocks

    def action_apply(self):
        self.ensure_one()
        lines = self.employee_line_ids
        employees = lines.employee_id
        if not employees:
            raise UserError(self.env._("Elige al menos un empleado."))
        if len(employees) < len(lines):
            raise UserError(self.env._("Hay empleados repetidos en la lista."))
        blocks = self._sv_blocks()
        Schedule = self.env['sv.employee.schedule']
        Schedule._sv_clear_range(employees, self.date_from, self.date_to)
        Schedule.create([
            {
                'employee_id': line.employee_id.id,
                'date_from': start,
                'date_to': end,
                'resource_calendar_id': calendar.id,
                'rest_dayofweek': line.rest_dayofweek,
            }
            for line in lines
            for start, end, calendar in blocks
        ])
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Horarios programados"),
            'res_model': 'sv.employee.schedule',
            'view_mode': 'list,calendar,form',
            'domain': [('employee_id', 'in', employees.ids),
                       ('date_to', '>=', self.date_from), ('date_from', '<=', self.date_to)],
        }


class SvScheduleWizardLine(models.TransientModel):
    _name = 'sv.schedule.wizard.line'
    _description = 'Turno de la rotación'
    _order = 'sequence, id'

    wizard_id = fields.Many2one('sv.schedule.wizard', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    resource_calendar_id = fields.Many2one('resource.calendar', string="Turno", required=True)


class SvScheduleWizardEmployee(models.TransientModel):
    _name = 'sv.schedule.wizard.employee'
    _description = 'Empleado a programar'

    wizard_id = fields.Many2one('sv.schedule.wizard', required=True, ondelete='cascade')
    employee_id = fields.Many2one('hr.employee', string="Empleado", required=True)
    department_id = fields.Many2one(related='employee_id.department_id', string="Departamento")
    rest_dayofweek = fields.Selection(
        WEEKDAYS, string="Día de descanso",
        help="Vacío: descansa los días que su turno no trabaja.")

    @api.onchange('employee_id')
    def _onchange_employee_id(self):
        if self.employee_id and not self.rest_dayofweek:
            self.rest_dayofweek = self.wizard_id.rest_dayofweek or self._sv_last_rest_day(self.employee_id)

    @api.model
    def _sv_last_rest_day(self, employee):
        """Para empezar: el día de descanso de su programación más reciente."""
        return self.env['sv.employee.schedule'].search(
            [('employee_id', '=', employee.id)], order='date_from desc', limit=1).rest_dayofweek or False
