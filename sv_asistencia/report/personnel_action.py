"""Acción de personal: llegadas tarde y faltas de un empleado en una quincena, para firmar."""
from calendar import monthrange

from datetime import datetime, time

from pytz import timezone, utc

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_round

MONTHS = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre',
          'octubre', 'noviembre', 'diciembre']
WEEKDAYS = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']
DEFAULT_TZ = 'America/El_Salvador'


def _clock(value, tz):
    """Datetime UTC naive → '8:05 a. m.'."""
    if not value:
        return ''
    local = utc.localize(value).astimezone(tz)
    return '%d:%02d %s' % (local.hour % 12 or 12, local.minute, 'a. m.' if local.hour < 12 else 'p. m.')


def _long_date(day):
    return '%d de %s de %d' % (day.day, MONTHS[day.month - 1], day.year)


def _half_month(day):
    if day.day <= 15:
        return day.replace(day=1), day.replace(day=15)
    return day.replace(day=16), day.replace(day=monthrange(day.year, day.month)[1])


class ReportPersonnelAction(models.AbstractModel):
    _name = 'report.sv_asistencia.report_personnel_action'
    _description = 'Acción de personal (llegadas tarde y faltas)'

    @api.model
    def _get_records(self, docids):
        """(llegadas tarde, faltas) que van en el documento."""
        return self.env['sv.late.arrival'].browse(docids), self.env['sv.absence']

    @api.model
    def _get_report_values(self, docids, data=None):
        lates, absences = self._get_records(docids)
        lates = lates.filtered(lambda r: r.minutes > 0)
        if not lates and not absences:
            raise UserError(self.env._("No hay llegadas tarde ni faltas para imprimir."))
        groups = {}
        for record in list(lates) + list(absences):
            key = (record.employee_id, record.close_id or _half_month(record.date))
            groups.setdefault(key, {'lates': self.env['sv.late.arrival'], 'absences': self.env['sv.absence']})
            groups[key]['lates' if record._name == 'sv.late.arrival' else 'absences'] |= record
        actions = [self._prepare_action(employee, period, recs['lates'], recs['absences'])
                   for (employee, period), recs in sorted(
                       groups.items(), key=lambda item: (item[0][0].name or '', self._period_dates(item[0][1])))]
        return {
            'doc_ids': docids,
            'docs': lates or absences,
            'actions': actions,
            'issue_date': _long_date(fields.Date.context_today(self)),
        }

    @api.model
    def _period_dates(self, period):
        """(desde, hasta, quincena de pago) de un cierre o de una quincena del calendario."""
        if isinstance(period, models.BaseModel):
            return period.date_from, period.date_to, period.pay_date_from
        return period[0], period[1], period[0]

    @api.model
    def _prepare_action(self, employee, period, lates, absences):
        date_from, date_to, pay_from = self._period_dates(period)
        contract = employee.sudo()._get_contracts(date_from, date_to, states=['open', 'close'])[:1]
        tz = timezone(employee.tz or DEFAULT_TZ)
        Parameter = self.env['sv.rule.parameter']
        grace = Parameter._get_parameter_from_code('sv_late_grace_minutes', date_to)
        if (date_to - date_from).days + 1 > 16:
            grace *= 2  # período mensual
        days_per_month = Parameter._get_parameter_from_code('sv_days_per_month', date_to)
        hours_per_day = Parameter._get_parameter_from_code('sv_hours_per_day', date_to)
        wage = contract.wage or 0.0

        pending_minutes = sum(lates.filtered(lambda r: r.state == 'pending').mapped('minutes'))
        deducted_minutes = pending_minutes if pending_minutes > grace else 0
        late_amount = float_round(deducted_minutes * wage / days_per_month / hours_per_day / 60, 2)
        pending_absences = len(absences.filtered(lambda r: r.state == 'pending'))
        absence_amount = float_round(pending_absences * wage / days_per_month, 2)
        currency = employee.company_id.currency_id

        # justificadas con permiso sin goce: no son llegada tarde ni falta, pero ese tiempo se descuenta
        unpaid_days = unpaid_hours = 0.0
        for record in lates.filtered(lambda r: r.state == 'justified' and r.leave_id.holiday_status_id.unpaid):
            hours = record.leave_id.number_of_hours
            calendar = record.resource_calendar_id or contract.resource_calendar_id
            day_hours = calendar and calendar.get_work_hours_count(
                tz.localize(datetime.combine(record.date, time.min)),
                tz.localize(datetime.combine(record.date, time.max)),
                compute_leaves=False) or hours_per_day
            unpaid_hours += hours
            unpaid_days += hours / day_hours
        unpaid_absences = absences.filtered(lambda r: r.state == 'justified' and r.leave_id.holiday_status_id.unpaid)
        unpaid_days += len(unpaid_absences)
        unpaid_amount = float_round(unpaid_days * wage / days_per_month, 2)
        unpaid_parts = []
        if unpaid_absences:
            unpaid_parts.append('%d día%s' % (len(unpaid_absences), '' if len(unpaid_absences) == 1 else 's'))
        if unpaid_hours:
            hours, minutes = divmod(int(round(unpaid_hours * 60)), 60)
            unpaid_parts.append('%d:%02d h' % (hours, minutes))

        def leave_text(record):
            return record.leave_type_id.name if record.state == 'justified' else ''

        def unpaid(record):
            return record.state == 'justified' and record.leave_id.holiday_status_id.unpaid

        return {
            'employee': employee,
            'company': employee.company_id,
            'manager': employee.parent_id,
            'period': 'Planilla de la %s quincena de %s de %d' % (
                'primera' if pay_from.day <= 15 else 'segunda', MONTHS[pay_from.month - 1], pay_from.year),
            'period_range': 'asistencia del %s al %s' % (date_from.strftime('%d/%m/%Y'), date_to.strftime('%d/%m/%Y')),
            'late_rows': [{
                'date': record.date.strftime('%d/%m/%Y'),
                'weekday': WEEKDAYS[record.date.weekday()],
                'scheduled': _clock(record.scheduled_start, tz),
                'check_in': _clock(record.check_in, tz),
                'minutes': record.minutes,
                'justified': record.state == 'justified',
                'unpaid': unpaid(record),
                'leave': leave_text(record),
                'reason': record.justification or '',
            } for record in lates.sorted('date')],
            'absence_rows': [{
                'date': record.date.strftime('%d/%m/%Y'),
                'weekday': WEEKDAYS[record.date.weekday()],
                'hours': '%g h' % record.scheduled_hours,
                'justified': record.state == 'justified',
                'unpaid': unpaid(record),
                'leave': leave_text(record),
                'reason': record.justification or '',
            } for record in absences.sorted('date')],
            'late_total': sum(lates.mapped('minutes')),
            'late_pending': pending_minutes,
            'late_justified': sum(lates.filtered(lambda r: r.state == 'justified').mapped('minutes')),
            'grace': grace,
            'late_deducted': deducted_minutes,
            'late_amount': late_amount,
            'absence_pending': pending_absences,
            'absence_amount': absence_amount,
            'unpaid_text': ' + '.join(unpaid_parts),
            'unpaid_amount': unpaid_amount,
            'total_amount': late_amount + absence_amount + unpaid_amount,
            'format_amount': lambda amount: '%s %s' % (currency.symbol or '$', '{:,.2f}'.format(amount)),
        }


class ReportPersonnelActionAbsence(models.AbstractModel):
    _name = 'report.sv_asistencia.report_personnel_action_absence'
    _inherit = 'report.sv_asistencia.report_personnel_action'
    _description = 'Acción de personal (faltas)'

    @api.model
    def _get_records(self, docids):
        return self.env['sv.late.arrival'], self.env['sv.absence'].browse(docids)


class ReportPersonnelActionClose(models.AbstractModel):
    _name = 'report.sv_asistencia.report_personnel_action_close'
    _inherit = 'report.sv_asistencia.report_personnel_action'
    _description = 'Acción de personal (cierre de quincena)'

    @api.model
    def _get_records(self, docids):
        lates, absences = self.env['sv.late.arrival'], self.env['sv.absence']
        for line in self.env['sv.attendance.close.line'].browse(docids):
            records = line._sv_personnel_action_records()
            if records:
                lates |= records[0]
                absences |= records[1]
        return lates, absences
