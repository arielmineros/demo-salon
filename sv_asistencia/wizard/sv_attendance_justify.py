"""Justificar llegadas tarde o faltas con un permiso de Ausencias."""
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

    def _leave_values(self, record):
        values = {
            'employee_id': record.employee_id.id,
            'holiday_status_id': self.leave_type_id.id,
            'request_date_from': record.date,
            'request_date_to': record.date,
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

    def action_confirm(self):
        self.ensure_one()
        records = [record for record in list(self.late_ids) + list(self.absence_ids) if record.state == 'pending']
        if not records:
            raise UserError(self.env._("Los registros elegidos ya están justificados."))
        self.late_ids._sv_check_not_locked()
        self.absence_ids._sv_check_not_locked()
        for record in records:
            leave = self.env['hr.leave'].create(self._leave_values(record))
            if leave.state in ('confirm', 'validate1'):
                leave.action_validate()
            for attachment in self.attachment_ids:
                attachment.copy({'res_model': 'hr.leave', 'res_id': leave.id})
            # el cálculo del día (al aprobar el permiso) deja el registro justificado; por si el permiso
            # no cubre todo, se vuelve a calcular aquí
            self.env['sv.attendance.engine']._sv_recompute(record.employee_id, record.date, record.date)
            if record.state != 'justified':
                raise UserError(self.env._(
                    "El permiso no cubre todo el tiempo de %(record)s. Revisa el horario del permiso en Ausencias.",
                    record=record.display_name))
        self.attachment_ids.unlink()
        return {'type': 'ir.actions.act_window_close'}
