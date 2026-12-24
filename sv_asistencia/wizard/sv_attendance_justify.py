"""Justificar llegadas tarde o faltas con un permiso de Ausencias."""
from datetime import timedelta

from pytz import timezone, utc

from odoo import api, fields, models
from odoo.exceptions import UserError

DEFAULT_TZ = 'America/El_Salvador'


def _local_hour(value, tz):
    """Datetime UTC naive → hora local en decimal, al minuto (8:14:40 → 8.2333)."""
    local = utc.localize(value).astimezone(tz)
    return local.hour + local.minute / 60


class SvAttendanceJustify(models.TransientModel):
    _name = 'sv.attendance.justify'
    _description = 'Justificar llegadas tarde o faltas'

    late_ids = fields.Many2many('sv.late.arrival', string="Llegadas tarde")
    absence_ids = fields.Many2many('sv.absence', string="Faltas")
    leave_type_id = fields.Many2one(
        'hr.leave.type', string="Tipo de permiso", required=True,
        default=lambda self: self.env.ref('sv_rrhh.leave_type_paid_permission', raise_if_not_found=False),
        domain="leave_type_domain",
        help="Con goce de sueldo: no se descuenta. Sin goce: se descuenta como permiso sin goce.")
    leave_type_domain = fields.Char(compute='_compute_leave_type_domain')
    leave_type_unpaid = fields.Boolean(related='leave_type_id.unpaid')
    leave_type_support_document = fields.Boolean(related='leave_type_id.support_document')
    name = fields.Char(string="Motivo", required=True)
    attachment_ids = fields.Many2many('ir.attachment', string="Documento de respaldo")
    count = fields.Integer(compute='_compute_count')

    @api.depends('late_ids')
    def _compute_leave_type_domain(self):
        for wizard in self:
            # una llegada tarde es parte de un día: solo tipos que se piden por horas
            domain = [('active', '=', True)]
            if 'overtime_deductible' in self.env['hr.leave.type']._fields:
                # "Horas extra" de Asistencias: se paga con horas extra acumuladas, no justifica asistencia
                domain.append(('overtime_deductible', '=', False))
            if wizard.late_ids:
                domain.append(('request_unit', '=', 'hour'))
            wizard.leave_type_domain = str(domain)

    @api.depends('late_ids', 'absence_ids')
    def _compute_count(self):
        for wizard in self:
            wizard.count = len(wizard.late_ids) + len(wizard.absence_ids)

    def _leave_values(self, record, date_to=None):
        values = {
            'employee_id': record.employee_id.id,
            'holiday_status_id': self.leave_type_id.id,
            'request_date_from': record.date,
            'request_date_to': date_to or record.date,
            'private_name': self.name,
        }
        if record.resource_calendar_id:
            values['resource_calendar_id'] = record.resource_calendar_id.id
        if record._name == 'sv.late.arrival':
            if self.leave_type_id.request_unit != 'hour':
                raise UserError(self.env._(
                    "Una llegada tarde se justifica con un permiso por horas (por ejemplo, Permiso con goce de "
                    "sueldo). '%(type)s' se pide por días.", type=self.leave_type_id.name))
            tz = timezone(record.resource_calendar_id.tz or record.employee_id.tz or DEFAULT_TZ)
            values.update({
                'request_unit_hours': True,
                'request_hour_from': _local_hour(record.scheduled_start, tz),
                'request_hour_to': _local_hour(record.check_in, tz),
            })
        return values

    def _leave_groups(self, records):
        """Un permiso por grupo: las faltas de días seguidos del mismo empleado y turno van juntas.

        Entre dos faltas puede haber días sin trabajo en el turno (el descanso): la incapacidad
        de sábado a lunes es un solo permiso. Las llegadas tarde van una por permiso (son por horas).
        """
        Schedule = self.env['sv.employee.schedule']
        groups = []
        for record in sorted(records, key=lambda r: (r._name, r.employee_id.id, r.date)):
            last = groups[-1][-1] if groups else None
            if (last and record._name == 'sv.absence' and last._name == 'sv.absence'
                    and last.employee_id == record.employee_id
                    and last.resource_calendar_id == record.resource_calendar_id):
                day = last.date + timedelta(days=1)
                while day < record.date:
                    calendar, rest_day = Schedule._sv_get_day(record.employee_id, day)
                    if calendar and not rest_day and calendar._works_on_date(day):
                        break
                    day += timedelta(days=1)
                else:
                    groups[-1].append(record)
                    continue
            groups.append([record])
        return groups

    def _not_covered_message(self, record, leave):
        calendar = record.resource_calendar_id
        tz = timezone(calendar.tz or record.employee_id.tz or DEFAULT_TZ)

        def local(value):
            return utc.localize(value).astimezone(tz).strftime('%d/%m/%Y %H:%M')

        return self.env._(
            "El permiso no cubre todo el tiempo de %(record)s: el permiso va del %(start)s al %(end)s "
            "y el turno del día es %(calendar)s. Revisa el horario del permiso en Ausencias.",
            record=record.display_name, start=local(leave.date_from), end=local(leave.date_to),
            calendar=calendar.display_name or "-")

    def action_confirm(self):
        self.ensure_one()
        records = [record for record in list(self.late_ids) + list(self.absence_ids) if record.state == 'pending']
        if not records:
            raise UserError(self.env._("Los registros elegidos ya están justificados."))
        self.late_ids._sv_check_not_locked()
        self.absence_ids._sv_check_not_locked()
        for group in self._leave_groups(records):
            leave = self.env['hr.leave'].create(self._leave_values(group[0], group[-1].date))
            if leave.state in ('confirm', 'validate1'):
                leave.action_validate()
            for attachment in self.attachment_ids:
                attachment.copy({'res_model': 'hr.leave', 'res_id': leave.id})
            # el cálculo del día (al aprobar el permiso) deja el registro justificado; por si el permiso
            # no cubre todo, se vuelve a calcular aquí
            self.env['sv.attendance.engine']._sv_recompute(group[0].employee_id, group[0].date, group[-1].date)
            for record in group:
                if record.state != 'justified':
                    raise UserError(self._not_covered_message(record, leave))
        self.attachment_ids.unlink()
        return {'type': 'ir.actions.act_window_close'}
