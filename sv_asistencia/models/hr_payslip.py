from datetime import timedelta

from odoo import fields, models
from odoo.fields import Command

# entrada de la nómina ← campo de la línea del cierre de asistencia
ATTENDANCE_INPUTS = {
    'SV_LATE_MINUTES': ('sv_rrhh.input_late_minutes', 'late_deducted_minutes'),
    'SV_OT_DAY': ('sv_rrhh.input_overtime_day', 'overtime_hours'),
    'SV_HOLIDAY_DAY': ('sv_rrhh.input_holiday_day', 'holiday_hours'),
    'SV_NIGHT_SHIFT': ('sv_rrhh.input_night_shift', 'night_hours'),
}


class HrPayslipInput(models.Model):
    _inherit = 'hr.payslip.input'

    sv_auto_attendance = fields.Boolean(
        string="Desde el cierre de asistencia",
        help="Línea puesta desde el cierre de asistencia aprobado; se reemplaza cada vez que se calcula la nómina.")


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    sv_late_minutes = fields.Integer(
        string="Llegadas tarde (min)", compute='_compute_sv_late_minutes',
        help="Minutos de llegada tarde sin justificar de los cierres de asistencia aprobados que toma esta nómina.")
    sv_attendance_warning = fields.Char(compute='_compute_sv_attendance_warning')

    def _compute_sv_late_minutes(self):
        for slip in self:
            slip.sv_late_minutes = sum(slip._sv_late_records().mapped('minutes')) \
                if slip.employee_id and slip.date_from and slip.date_to else 0

    def _sv_late_records(self):
        """Llegadas tarde sin justificar que toma esta nómina: las de sus cierres de asistencia aprobados."""
        self.ensure_one()
        return self.env['sv.late.arrival'].sudo().search([
            ('employee_id', '=', self.employee_id.id),
            ('close_id', 'in', self._sv_attendance_closes().ids),
            ('state', '=', 'pending'),
            ('minutes', '>', 0),
        ])

    def _compute_sv_attendance_warning(self):
        for slip in self:
            warning = False
            if (slip.state in ('draft', 'verify') and slip.employee_id and slip.date_from and slip.date_to
                    and slip._sv_uses_late_rule() and not slip._sv_attendance_covered()):
                warning = self.env._(
                    "Esta planilla no tiene su cierre de asistencia aprobado: las llegadas tarde, faltas y "
                    "horas extra y horas nocturnas no se toman en esta nómina.")
            slip.sv_attendance_warning = warning

    # -------------------------------------------------------------------------
    # Cierres de asistencia
    # -------------------------------------------------------------------------

    def _sv_attendance_closes(self):
        """Cierres aprobados que se pagan en el período de la nómina (por su quincena de pago)."""
        self.ensure_one()
        return self.env['sv.attendance.close'].sudo().search([
            ('company_id', '=', self.employee_id.company_id.id),
            ('state', '=', 'approved'),
            ('pay_date_from', '>=', self.date_from),
            ('pay_date_to', '<=', self.date_to),
        ])

    def _sv_attendance_lines(self):
        self.ensure_one()
        return self._sv_attendance_closes().line_ids.filtered(lambda line: line.employee_id == self.employee_id)

    def _sv_attendance_covered(self):
        """Cada quincena del período de la nómina tiene su cierre aprobado."""
        self.ensure_one()
        days = set()
        for close in self._sv_attendance_closes():
            day = close.pay_date_from
            while day <= close.pay_date_to:
                days.add(day)
                day += timedelta(days=1)
        return (self.date_to - self.date_from).days + 1 <= len(days)

    def _sv_uses_late_rule(self):
        """La estructura de la nómina tiene la regla de llegadas tarde (planilla ordinaria).

        La planilla de incapacidad también la tiene (como en el Odoo 14, para escribir minutos a mano), pero
        no toma el cierre de asistencia: sus llegadas tarde, horas y otros descuentos ya van en la quincena
        ordinaria y se descontarían dos veces.
        """
        self.ensure_one()
        if not self.struct_id or self.struct_id == self.env.ref('sv_rrhh.structure_sick_leave',
                                                                raise_if_not_found=False):
            return False
        rule_ids = [rule_id for rule_id, _sequence in self.struct_id.get_all_rules()]
        return 'SV_LATE' in self.env['hr.salary.rule'].browse(rule_ids).mapped('code')

    def _sv_refresh_period_lines(self):
        """Además: llegadas tarde y horas extra desde los cierres de asistencia aprobados.

        Si RR. HH. escribió a mano una entrada del mismo tipo, se respeta la suya.
        """
        result = super()._sv_refresh_period_lines()
        for slip in self.filtered(lambda s: s.state in ('draft', 'verify') and s.contract_id):
            lines = slip._sv_attendance_lines() if slip._sv_uses_late_rule() else slip.env['sv.attendance.close.line']
            commands = [Command.delete(line.id) for line in slip.input_line_ids.filtered('sv_auto_attendance')]
            for code, (xmlid, field) in ATTENDANCE_INPUTS.items():
                manual = slip.input_line_ids.filtered(lambda l: l.code == code and not l.sv_auto_attendance)
                input_type = self.env.ref(xmlid, raise_if_not_found=False)
                amount = sum(lines.mapped(field))
                if manual or not input_type or not amount:
                    continue
                commands.append(Command.create({
                    'name': input_type.name,
                    'code': code,
                    'input_type_id': input_type.id,
                    'contract_id': slip.contract_id.id,
                    'amount': amount,
                    'sv_auto_attendance': True,
                }))
            if slip._sv_uses_late_rule():
                # otros descuentos aprobados: se suman a los manuales y a los de préstamos
                input_type = self.env.ref('sv_rrhh.input_other_deduction', raise_if_not_found=False)
                deductions = slip._sv_attendance_closes().other_deduction_ids.filtered(
                    lambda d: d.state == 'approved' and d.employee_id == slip.employee_id)
                for deduction in deductions if input_type else ():
                    commands.append(Command.create({
                        'name': deduction._sv_payslip_name(),
                        'code': 'SV_OTHER_DED',
                        'input_type_id': input_type.id,
                        'contract_id': slip.contract_id.id,
                        'amount': deduction.amount,
                        'sv_auto_attendance': True,
                    }))
            if commands:
                slip.input_line_ids = commands
        return result

    def _sv_absence_days(self):
        """Las faltas del cierre aprobado descuentan días, como un permiso sin goce."""
        days = super()._sv_absence_days()
        if self._sv_uses_late_rule():
            days += sum(self._sv_attendance_lines().mapped('absence_days'))
        return days

    def _sv_day_calendar(self, day):
        """La jornada de cada día es la del turno programado, si lo hay; el día de descanso no tiene jornada."""
        calendar, rest_day = self.env['sv.employee.schedule']._sv_get_day(self.employee_id, day)
        if rest_day:
            return self.env['resource.calendar']
        return calendar or super()._sv_day_calendar(day)

    def action_sv_view_late_arrivals(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Llegadas tarde"),
            'res_model': 'sv.late.arrival',
            'view_mode': 'list',
            'domain': [('id', 'in', self._sv_late_records().ids)],
            'context': {'create': False},
        }
