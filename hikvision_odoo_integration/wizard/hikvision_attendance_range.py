# -*- coding: utf-8 -*-
from datetime import datetime, time

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError


def _first_day_of_month(record):
    return fields.Date.context_today(record).replace(day=1)


class HikvisionAttendanceDownload(models.TransientModel):
    """Ask for the date range of the attendance to download from the device."""

    _name = 'hikvision.attendance.download'
    _description = 'Download Hikvision Attendance by Date Range'

    device_id = fields.Many2one(
        'hikvision.device', string='Dispositivo', required=True)
    date_from = fields.Date(string='Desde', required=True, default=_first_day_of_month)
    date_to = fields.Date(string='Hasta', required=True, default=fields.Date.context_today)

    def action_confirm(self):
        self.ensure_one()
        if self.date_from > self.date_to:
            raise UserError(_("La fecha Desde no puede ser mayor que la fecha Hasta."))
        self.device_id._queue_download_range(self.date_from, self.date_to)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Descarga en cola'),
                'message': _('Se descargarán las marcaciones del %(start)s al %(end)s. '
                             'Puedes ver el avance en Queue Jobs.',
                             start=self.date_from, end=self.date_to),
                'type': 'info',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }


class HikvisionAttendanceClean(models.TransientModel):
    """Delete the attendances of the Hikvision employees in a date range."""

    _name = 'hikvision.attendance.clean'
    _description = 'Clean Hikvision Attendance by Date Range'

    date_from = fields.Date(string='Desde', required=True, default=_first_day_of_month)
    date_to = fields.Date(string='Hasta', required=True, default=fields.Date.context_today)
    employee_ids = fields.Many2many(
        'hr.employee', string='Empleados',
        domain="[('hikvision_number', '!=', False)]",
        help="Déjalo vacío para limpiar a todos los empleados vinculados al Hikvision.")
    attendance_count = fields.Integer(
        string='Asistencias a borrar', compute='_compute_attendance_count')

    def _get_attendance_domain(self):
        self.ensure_one()
        local_tz = pytz.timezone(self.env.user.tz or 'UTC')
        start = local_tz.localize(datetime.combine(self.date_from, time.min)).astimezone(pytz.UTC)
        end = local_tz.localize(datetime.combine(self.date_to, time.max)).astimezone(pytz.UTC)
        domain = [
            ('employee_id.hikvision_number', '!=', False),
            ('adjustment_approval_id', '=', False),
            ('check_in', '>=', start.replace(tzinfo=None)),
            ('check_in', '<=', end.replace(tzinfo=None)),
        ]
        if self.employee_ids:
            domain.append(('employee_id', 'in', self.employee_ids.ids))
        return domain

    @api.depends('date_from', 'date_to', 'employee_ids')
    def _compute_attendance_count(self):
        for wizard in self:
            if wizard.date_from and wizard.date_to and wizard.date_from <= wizard.date_to:
                wizard.attendance_count = self.env['hr.attendance'].search_count(
                    wizard._get_attendance_domain())
            else:
                wizard.attendance_count = 0

    def action_confirm(self):
        self.ensure_one()
        if self.date_from > self.date_to:
            raise UserError(_("La fecha Desde no puede ser mayor que la fecha Hasta."))
        attendances = self.env['hr.attendance'].search(self._get_attendance_domain())
        count = len(attendances)
        attendances.unlink()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Marcaciones borradas'),
                'message': _('Se borraron %s asistencias.', count),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
