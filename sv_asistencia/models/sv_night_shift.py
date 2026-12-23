"""Horas nocturnas del turno: lo marcado dentro de la jornada y de la franja nocturna (sin aprobación)."""
from odoo import api, fields, models


class SvNightShift(models.Model):
    _name = 'sv.night.shift'
    _inherit = 'sv.attendance.detail'
    _description = 'Horas nocturnas del turno'
    _sv_user_fields = ()

    check_in = fields.Datetime(string="Entrada", readonly=True)
    check_out = fields.Datetime(string="Salida", readonly=True)
    hours = fields.Float(
        string="Horas nocturnas", readonly=True, aggregator='sum',
        help="Tiempo marcado dentro de la jornada del turno que cae en la franja nocturna (parámetro "
             "sv_night_hours). Solo para empleados con 'Aplicar horas nocturnas'; se pagan solas, sin aprobación.")

    _sql_constraints = [
        ('sv_night_shift_employee_date_unique', 'unique(employee_id, date)',
         "Ya hay horas nocturnas de ese empleado ese día."),
    ]

    @api.depends('employee_id', 'date', 'hours')
    def _compute_display_name(self):
        for record in self:
            record.display_name = "%s · %s" % (
                record.employee_id.name or '', record.date and record.date.strftime('%d/%m/%Y') or '')
