from datetime import date, datetime, timedelta

from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from freezegun import freeze_time

from odoo.tests import Form, TransactionCase, tagged

# El Salvador es UTC-6 todo el año: hora local + 6 = UTC
UTC_OFFSET = timedelta(hours=6)
# la asistencia hasta el corte se aplica en la planilla de su misma quincena
PAY = (date(2026, 10, 1), date(2026, 10, 15))


@tagged('post_install', '-at_install', 'sv_asistencia')
class TestSvAsistencia(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id |= (cls.env.ref('om_hr_payroll.group_hr_payroll_manager')
                                   | cls.env.ref('hr_attendance.group_hr_attendance_manager')
                                   | cls.env.ref('hr_holidays.group_hr_holidays_manager'))
        cls.company = cls.env['res.company'].create({
            'name': 'Empresa SV',
            'country_id': cls.env.ref('base.sv').id,
            'currency_id': cls.env.ref('base.USD').id,
        })
        cls.env.user.company_ids |= cls.company
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        # L-V 8-12 y 13-17, sábado 8-12
        cls.calendar = cls.env.ref('sv_rrhh.resource_calendar_sv_44h')
        cls.afternoon = cls.env['resource.calendar'].create({
            'name': 'Turno tarde 14-22',
            'company_id': cls.company.id,
            'tz': 'America/El_Salvador',
            'attendance_ids': [Command.clear()] + [
                Command.create({'name': 'Tarde', 'dayofweek': str(day), 'hour_from': 14, 'hour_to': 22,
                                'day_period': 'afternoon'})
                for day in range(6)
            ],
        })
        cls.journal = cls.env['account.journal'].create({
            'name': 'Sueldos', 'code': 'SUEL', 'type': 'general', 'company_id': cls.company.id,
        })
        cls.contract_type = cls.env['hr.contract.type'].search([], limit=1) or \
            cls.env['hr.contract.type'].create({'name': 'Permanente'})
        cls.employee = cls._create_employee('Ana')

    @classmethod
    def _create_employee(cls, name, wage=800.0):
        employee = cls.env['hr.employee'].create({
            'name': name,
            'company_id': cls.company.id,
            'resource_calendar_id': cls.calendar.id,
            'tz': 'America/El_Salvador',
            'sv_afp_id': cls.env.ref('sv_rrhh.afp_confia').id,
        })
        cls.env['hr.contract'].create({
            'name': 'Contrato %s' % name,
            'employee_id': employee.id,
            'company_id': cls.company.id,
            'date_start': date(2025, 1, 1),
            'wage': wage,
            'schedule_pay': 'semi-monthly',
            'struct_id': cls.env.ref('sv_rrhh.structure_regular').id,
            'resource_calendar_id': cls.calendar.id,
            'type_id': cls.contract_type.id,
            'state': 'open',
        })
        return employee

    def _punch(self, day, hour, minute, second=0, employee=None, hours=8):
        check_in = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute, second=second)
        check_in += UTC_OFFSET
        return self.env['hr.attendance'].create({
            'employee_id': (employee or self.employee).id,
            'check_in': check_in,
            'check_out': check_in + timedelta(hours=hours),
        })

    def _justify(self, records, reason='Cita médica', leave_type='sv_rrhh.leave_type_paid_permission'):
        action = records.action_justify()
        wizard = Form(self.env['sv.attendance.justify'].with_context(action['context']))
        wizard.leave_type_id = self.env.ref(leave_type)
        wizard.name = reason
        wizard.save().action_confirm()

    def _late(self, day, employee=None):
        return self.env['sv.late.arrival'].search([
            ('employee_id', '=', (employee or self.employee).id), ('date', '=', day)])

    def _payslip(self, date_from, date_to, inputs=None, employee=None):
        payslip = self.env['hr.payslip'].create({
            'name': 'Nómina de prueba',
            'employee_id': (employee or self.employee).id,
            'struct_id': self.env.ref('sv_rrhh.structure_regular').id,
            'date_from': date_from,
            'date_to': date_to,
            'journal_id': self.journal.id,
            'input_line_ids': [
                Command.create({'input_type_id': self.env.ref(xmlid).id, 'code': code, 'name': code,
                                'amount': amount})
                for xmlid, code, amount in (inputs or [])
            ],
        })
        payslip.compute_sheet()
        return payslip

    # -------------------------------------------------------------------------
    # Cálculo de cada día
    # -------------------------------------------------------------------------

    def test_late_minutes_whole_minutes(self):
        """Lunes 5-oct-2026, entrada 8:00: marca 8:05:40 → 5 minutos."""
        self._punch(date(2026, 10, 5), 8, 5, 40)
        late = self._late(date(2026, 10, 5))
        self.assertEqual(late.minutes, 5)
        self.assertEqual(late.resource_calendar_id, self.calendar)

    def test_on_time_and_no_punch(self):
        self._punch(date(2026, 10, 5), 7, 55)
        self.assertFalse(self._late(date(2026, 10, 5)))
        self.env['sv.attendance.engine']._sv_recompute(self.employee, date(2026, 10, 6), date(2026, 10, 6))
        self.assertFalse(self._late(date(2026, 10, 6)), "Un día sin marcación no es llegada tarde")

    def test_lunch_not_counted(self):
        """Marca 13:30: 8-12 (240) + 13:00-13:30 (30); el almuerzo no cuenta."""
        self._punch(date(2026, 10, 5), 13, 30, hours=3)
        self.assertEqual(self._late(date(2026, 10, 5)).minutes, 270)

    def test_holiday_and_leave(self):
        self.env['resource.calendar.leaves'].create({
            'name': 'Asueto de prueba',
            'company_id': self.company.id,
            'calendar_id': False,
            'date_from': datetime(2026, 10, 6, 6, 0),
            'date_to': datetime(2026, 10, 7, 5, 59, 59),
            'time_type': 'leave',
        })
        self._punch(date(2026, 10, 6), 9, 0)
        self.assertFalse(self._late(date(2026, 10, 6)), "En asueto no hay llegada tarde")

        # medio día de permiso en la mañana: la entrada es la de la tarde (13:00)
        self.env['resource.calendar.leaves'].create({
            'name': 'Permiso mañana',
            'company_id': self.company.id,
            'resource_id': self.employee.resource_id.id,
            'calendar_id': self.calendar.id,
            'date_from': datetime(2026, 10, 7, 8, 0) + UTC_OFFSET,
            'date_to': datetime(2026, 10, 7, 12, 0) + UTC_OFFSET,
            'time_type': 'leave',
        })
        self._punch(date(2026, 10, 7), 13, 10, hours=4)
        self.assertEqual(self._late(date(2026, 10, 7)).minutes, 10)

    def test_attendance_changes_recompute(self):
        attendance = self._punch(date(2026, 10, 5), 8, 30)
        self.assertEqual(self._late(date(2026, 10, 5)).minutes, 30)
        attendance.check_in = datetime(2026, 10, 5, 8, 10) + UTC_OFFSET
        self.assertEqual(self._late(date(2026, 10, 5)).minutes, 10)
        attendance.unlink()
        self.assertFalse(self._late(date(2026, 10, 5)))

    def test_justification_survives_cleaning_punches(self):
        """Limpiar las marcaciones y volver a descargarlas no pierde la justificación."""
        attendance = self._punch(date(2026, 10, 5), 8, 30)
        self._justify(self._late(date(2026, 10, 5)), 'Tráfico')
        attendance.unlink()
        late = self._late(date(2026, 10, 5))
        self.assertEqual(late.state, 'justified')
        self._punch(date(2026, 10, 5), 8, 30)
        self.assertEqual((late.state, late.minutes, late.justification), ('justified', 30, 'Tráfico'))

    # -------------------------------------------------------------------------
    # Horarios programados
    # -------------------------------------------------------------------------

    def test_scheduled_shift_replaces_contract(self):
        self._punch(date(2026, 10, 5), 14, 10)
        # horario del contrato: 8-12 (240) + 13:00-14:10 (70)
        self.assertEqual(self._late(date(2026, 10, 5)).minutes, 310, "Con el horario del contrato")
        self.env['sv.employee.schedule'].create({
            'employee_id': self.employee.id,
            'date_from': date(2026, 10, 5),
            'date_to': date(2026, 10, 11),
            'resource_calendar_id': self.afternoon.id,
        })
        late = self._late(date(2026, 10, 5))
        self.assertEqual(late.minutes, 10, "Con el turno programado 14-22")
        self.assertEqual(late.resource_calendar_id, self.afternoon)

    def test_schedule_overlap(self):
        Schedule = self.env['sv.employee.schedule']
        Schedule.create({'employee_id': self.employee.id, 'date_from': date(2026, 10, 5),
                         'date_to': date(2026, 10, 11), 'resource_calendar_id': self.afternoon.id})
        with self.assertRaises(ValidationError):
            Schedule.create({'employee_id': self.employee.id, 'date_from': date(2026, 10, 11),
                             'date_to': date(2026, 10, 18), 'resource_calendar_id': self.calendar.id})

    def test_rotation_wizard(self):
        other = self._create_employee('Luis')
        wizard = Form(self.env['sv.schedule.wizard'])
        wizard.employee_ids.add(self.employee)
        wizard.employee_ids.add(other)
        wizard.date_from = date(2026, 11, 2)
        wizard.date_to = date(2026, 11, 22)
        wizard.mode = 'rotation'
        wizard.weeks = 1
        for calendar in (self.calendar, self.afternoon):
            with wizard.line_ids.new() as line:
                line.resource_calendar_id = calendar
        wizard.save().action_apply()
        rows = self.env['sv.employee.schedule'].search([('employee_id', '=', self.employee.id)], order='date_from')
        self.assertEqual([(r.date_from, r.date_to, r.resource_calendar_id) for r in rows], [
            (date(2026, 11, 2), date(2026, 11, 8), self.calendar),
            (date(2026, 11, 9), date(2026, 11, 15), self.afternoon),
            (date(2026, 11, 16), date(2026, 11, 22), self.calendar),
        ])
        self.assertEqual(self.env['sv.employee.schedule'].search_count([('employee_id', '=', other.id)]), 3)

        # cambio puntual: Ana cubre la tarde el 17 y 18; la fila de esa semana se parte en dos
        wizard = Form(self.env['sv.schedule.wizard'])
        wizard.employee_ids.add(self.employee)
        wizard.date_from = date(2026, 11, 17)
        wizard.date_to = date(2026, 11, 18)
        wizard.resource_calendar_id = self.afternoon
        wizard.save().action_apply()
        rows = self.env['sv.employee.schedule'].search([('employee_id', '=', self.employee.id)], order='date_from')
        self.assertEqual([(r.date_from, r.date_to, r.resource_calendar_id) for r in rows], [
            (date(2026, 11, 2), date(2026, 11, 8), self.calendar),
            (date(2026, 11, 9), date(2026, 11, 15), self.afternoon),
            (date(2026, 11, 16), date(2026, 11, 16), self.calendar),
            (date(2026, 11, 17), date(2026, 11, 18), self.afternoon),
            (date(2026, 11, 19), date(2026, 11, 22), self.calendar),
        ])

    # -------------------------------------------------------------------------
    # Faltas y horas extra
    # -------------------------------------------------------------------------

    def _full_period(self, date_from, date_to, late=None, skip=(), check_out=None, employee=None):
        """Marca todos los días del turno a las 8:00 (salida 17:00, sábado 12:00), salvo lo indicado."""
        late, check_out = late or {}, check_out or {}
        day = date_from
        while day <= date_to:
            if day.weekday() < 6 and day not in skip:
                hour, minute = late.get(day, (8, 0))
                start = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)
                end_hour = check_out.get(day, (17, 0) if day.weekday() < 5 else (12, 0))
                end = datetime.combine(day, datetime.min.time()).replace(hour=end_hour[0], minute=end_hour[1])
                self.env['hr.attendance'].create({
                    'employee_id': (employee or self.employee).id,
                    'check_in': start + UTC_OFFSET,
                    'check_out': end + UTC_OFFSET,
                })
            day += timedelta(days=1)

    def _absences(self, employee=None):
        return self.env['sv.absence'].search([('employee_id', '=', (employee or self.employee).id)])

    def _overtime(self, day):
        return self.env['sv.overtime'].search([('employee_id', '=', self.employee.id), ('date', '=', day)])

    def test_absence(self):
        # primera marcación el lunes 5; el martes 6 no marca; el domingo 11 no es día de turno
        self._full_period(date(2026, 10, 5), date(2026, 10, 12), skip={date(2026, 10, 6)})
        absences = self._absences().filtered(lambda a: a.date <= date(2026, 10, 12))
        self.assertEqual(absences.mapped('date'), [date(2026, 10, 6)],
                         "Ni antes de la primera marcación ni en el día de descanso hay faltas")
        self.assertEqual(absences.scheduled_hours, 8)

        # con un permiso aprobado ese día ya no es falta
        self.env['resource.calendar.leaves'].create({
            'name': 'Permiso',
            'company_id': self.company.id,
            'resource_id': self.employee.resource_id.id,
            'calendar_id': self.calendar.id,
            'date_from': datetime(2026, 10, 6, 6, 0),
            'date_to': datetime(2026, 10, 7, 5, 59, 59),
            'time_type': 'leave',
        })
        self.env['sv.attendance.engine']._sv_recompute(self.employee, date(2026, 10, 6), date(2026, 10, 6))
        self.assertFalse(self._absences().filtered(lambda a: a.date == date(2026, 10, 6)))

    def test_overtime(self):
        self._full_period(date(2026, 10, 5), date(2026, 10, 10), check_out={
            date(2026, 10, 6): (20, 0),     # 3 h después del turno
            date(2026, 10, 7): (17, 10),    # 10 minutos: no llega a 30
            date(2026, 10, 8): (23, 59),    # salida puesta sola al final del día
        })
        overtime = self._overtime(date(2026, 10, 6))
        self.assertEqual(overtime.proposed_hours, 3.0)
        self.assertEqual((overtime.kind, overtime.state), ('overtime', 'proposed'))
        self.assertFalse(self._overtime(date(2026, 10, 7)))
        attendance = self.env['hr.attendance'].search([
            ('employee_id', '=', self.employee.id), ('check_in', '>=', datetime(2026, 10, 8)),
            ('check_in', '<', datetime(2026, 10, 9))])
        attendance.check_out = datetime(2026, 10, 9, 5, 59, 59)  # 23:59:59 hora local
        self.assertFalse(self._overtime(date(2026, 10, 8)), "No marcó la salida: no son horas extra")

        # llegar temprano no cuenta: 6:30-17:00 no tiene horas extra; 6:30-18:00 tiene 1 h
        self._punch(date(2026, 10, 19), 6, 30, hours=10.5)
        self.assertFalse(self._overtime(date(2026, 10, 19)), "Llegar temprano no es hora extra")
        self._punch(date(2026, 10, 20), 6, 30, hours=11.5)
        self.assertEqual(self._overtime(date(2026, 10, 20)).proposed_hours, 1.0)

        # domingo (sin turno): todo lo trabajado es hora extra
        self._punch(date(2026, 10, 11), 8, 0, hours=4)
        self.assertEqual(self._overtime(date(2026, 10, 11)).proposed_hours, 4.0)

    def test_holiday_hours(self):
        self.env['resource.calendar.leaves'].create({
            'name': 'Asueto de prueba',
            'company_id': self.company.id,
            'calendar_id': False,
            'date_from': datetime(2026, 10, 6, 6, 0),
            'date_to': datetime(2026, 10, 7, 5, 59, 59),
            'time_type': 'leave',
        })
        self._punch(date(2026, 10, 6), 8, 0, hours=5)
        overtime = self._overtime(date(2026, 10, 6))
        # 8:00-13:00 menos la hora de almuerzo del turno
        self.assertEqual((overtime.kind, overtime.proposed_hours), ('holiday', 4.0))

    # -------------------------------------------------------------------------
    # Cierre de quincena y planilla
    # -------------------------------------------------------------------------

    def _close(self, date_from=date(2026, 10, 1), date_to=date(2026, 10, 15), approve=True):
        close = self.env['sv.attendance.close'].create({'date_from': date_from, 'date_to': date_to})
        close.action_compute()
        if approve:
            close.action_approve_all_overtime()
            close.action_approve()
        return close

    def test_unreviewed_overtime_refused_on_close(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15), check_out={date(2026, 10, 8): (19, 0)})
        close = self._close(approve=False)
        overtime = close.overtime_ids
        self.assertEqual(overtime.state, 'proposed')
        close.action_approve()
        self.assertEqual((overtime.state, overtime.approved_hours, overtime.note),
                         ('refused', 0.0, 'No aprobada antes del cierre'))
        payslip = self._payslip(*PAY)
        self.assertFalse(self._input(payslip, 'SV_OT_DAY'))

    def _input(self, payslip, code):
        return payslip.input_line_ids.filtered(lambda line: line.code == code)

    def _rule(self, payslip, code):
        return sum(payslip.line_ids.filtered(lambda line: line.code == code).mapped('total'))

    def test_close_summary(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15), skip={date(2026, 10, 7)},
                          late={date(2026, 10, 5): (8, 12), date(2026, 10, 6): (8, 9)},
                          check_out={date(2026, 10, 8): (19, 0)})
        close = self._close(approve=False)
        self.assertEqual(close.name, 'Planilla 1-15 octubre 2026')
        line = close.line_ids.filtered(lambda l: l.employee_id == self.employee)
        self.assertEqual((line.late_days, line.late_minutes, line.late_deducted_minutes), (2, 21, 21))
        self.assertEqual(line.absence_days, 1)
        self.assertEqual((line.overtime_hours, line.overtime_pending_hours), (0.0, 2.0))
        action = close.overtime_ids.action_review_approve()
        review = Form(self.env['sv.overtime.review'].with_context(action['context']))
        with review.line_ids.edit(0) as review_line:
            review_line.hours = 1.5
        review.save().action_confirm()
        self.assertEqual(line.overtime_hours, 1.5)
        other = self._create_employee('Sin novedades')
        close.action_compute()
        self.assertIn(other, close.line_ids.employee_id)
        close.action_approve()
        self.assertEqual(close.state, 'approved')
        self.assertIn(other, close.line_ids.employee_id, "Al aprobar no se quitan los empleados sin novedades")
        with self.assertRaises(UserError, msg="Lo aprobado queda fijo"):
            close.late_ids[:1].action_justify()

    def test_payslip_from_close(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15), skip={date(2026, 10, 7)},
                          late={date(2026, 10, 5): (8, 12), date(2026, 10, 6): (8, 9)},
                          check_out={date(2026, 10, 8): (19, 0)})
        self._close()
        payslip = self._payslip(*PAY)
        self.assertFalse(payslip.sv_attendance_warning)
        late = self._input(payslip, 'SV_LATE_MINUTES')
        self.assertEqual(late.amount, 21, "Desde 21 se descuentan todos, incluidos los 20")
        self.assertTrue(late.sv_auto_attendance)
        self.assertEqual(self._input(payslip, 'SV_OT_DAY').amount, 2.0)
        self.assertAlmostEqual(self._rule(payslip, 'SV_LATE'), -21 * 800 / 30 / 8 / 60, places=4)
        # una falta: 14 de 15 días, menos las llegadas tarde
        self.assertAlmostEqual(self._rule(payslip, 'BASIC'), 400 * 14 / 15 - 21 * 800 / 30 / 8 / 60, places=2)
        self.assertAlmostEqual(self._rule(payslip, 'SV_OT_DAY'), 2 * 800 / 2 / 15 / 8 * 2, places=2)

    def test_grace_20_minutes_not_deducted(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15),
                          late={date(2026, 10, 5): (8, 12), date(2026, 10, 6): (8, 8)})
        self._close()
        payslip = self._payslip(*PAY)
        self.assertEqual(payslip.sv_late_minutes, 20)
        self.assertFalse(self._input(payslip, 'SV_LATE_MINUTES'), "20 minutos en la quincena no se descuentan")
        self.assertFalse(self._rule(payslip, 'SV_LATE'))
        self.assertAlmostEqual(self._rule(payslip, 'BASIC'), 400, places=2)

    def test_justified_in_draft_close(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15), skip={date(2026, 10, 7)},
                          late={date(2026, 10, 5): (8, 12), date(2026, 10, 6): (8, 9)})
        close = self._close(approve=False)
        self._justify(close.late_ids.filtered(lambda r: r.date == date(2026, 10, 6)))
        self._justify(close.absence_ids, 'Calamidad doméstica')
        close.action_approve()
        payslip = self._payslip(*PAY)
        self.assertFalse(self._input(payslip, 'SV_LATE_MINUTES'))
        self.assertAlmostEqual(self._rule(payslip, 'BASIC'), 400, places=2)

    def test_payslip_without_close(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15), late={date(2026, 10, 5): (9, 0)})
        payslip = self._payslip(*PAY)
        self.assertTrue(payslip.sv_attendance_warning)
        self.assertFalse(self._input(payslip, 'SV_LATE_MINUTES'))

    def test_manual_input_wins(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15), late={date(2026, 10, 5): (8, 40)})
        self._close()
        payslip = self._payslip(*PAY,
                                inputs=[('sv_rrhh.input_late_minutes', 'SV_LATE_MINUTES', 15)])
        line = self._input(payslip, 'SV_LATE_MINUTES')
        self.assertEqual(len(line), 1)
        self.assertEqual(line.amount, 15)
        self.assertFalse(line.sv_auto_attendance)

    def test_close_back_to_draft(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15), late={date(2026, 10, 5): (8, 40)})
        close = self._close()
        close.action_draft()
        self.assertEqual(close.state, 'draft')
        self._justify(close.late_ids, 'Tráfico')
        close.action_approve()
        payslip = self._payslip(*PAY)
        self.assertFalse(self._input(payslip, 'SV_LATE_MINUTES'))

    # -------------------------------------------------------------------------
    # Justificar con Ausencias e imprimir
    # -------------------------------------------------------------------------

    def test_justify_late_creates_leave(self):
        self._punch(date(2026, 10, 5), 8, 14, 40)
        late = self._late(date(2026, 10, 5))
        self.assertEqual((late.state, late.minutes), ('pending', 14))
        self._justify(late, 'Cita en el ISSS')
        leave = late.leave_id
        self.assertEqual(leave.state, 'validate')
        self.assertEqual(leave.holiday_status_id, self.env.ref('sv_rrhh.leave_type_paid_permission'))
        self.assertEqual((leave.request_hour_from, round(leave.request_hour_to, 4)), (8.0, round(8 + 14 / 60, 4)))
        self.assertEqual((late.state, late.minutes, late.justification), ('justified', 14, 'Cita en el ISSS'))

        # quitar la justificación rechaza el permiso y vuelve a contar
        late.action_unjustify()
        self.assertEqual(leave.state, 'refuse')
        self.assertEqual((late.state, late.leave_id), ('pending', self.env['hr.leave']))

    def test_day_type_not_allowed_for_late(self):
        self._punch(date(2026, 10, 5), 8, 20)
        with self.assertRaises(UserError):
            self._justify(self._late(date(2026, 10, 5)), leave_type='sv_rrhh.leave_type_vacation')

    def test_leave_registered_in_time_off_justifies(self):
        """Un permiso registrado directamente en Ausencias también justifica la falta."""
        self._full_period(date(2026, 10, 5), date(2026, 10, 9), skip={date(2026, 10, 7)})
        absence = self._absences().filtered(lambda a: a.date == date(2026, 10, 7))
        self.assertEqual(absence.state, 'pending')
        leave = self.env['hr.leave'].create({
            'employee_id': self.employee.id,
            'holiday_status_id': self.env.ref('sv_rrhh.leave_type_paid_permission').id,
            'request_date_from': date(2026, 10, 7),
            'request_date_to': date(2026, 10, 7),
            'private_name': 'Trámite personal',
        })
        leave.action_validate()
        self.assertEqual((absence.state, absence.leave_id), ('justified', leave))
        leave.action_refuse()
        self.assertEqual(absence.state, 'pending', "Si se rechaza el permiso vuelve a contar")

    def test_personnel_action_report(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15), skip={date(2026, 10, 7)},
                          late={date(2026, 10, 5): (8, 12), date(2026, 10, 6): (8, 9)})
        close = self._close(approve=False)
        html = self.env['ir.actions.report']._render_qweb_html(
            'sv_asistencia.report_personnel_action_close', close.line_ids.filtered(
                lambda l: l.employee_id == self.employee).ids)[0].decode()
        self.assertIn('ACCIÓN DE PERSONAL', html)
        self.assertIn('Planilla de la primera quincena de octubre de 2026', html)
        self.assertIn('Sin justificar', html)
        # 21 min × 800 / 30 / 8 / 60 = 1.17; una falta = 800 / 30 = 26.67
        self.assertIn('1.17', html)
        self.assertIn('26.67', html)
        html = self.env['ir.actions.report']._render_qweb_html(
            'sv_asistencia.report_personnel_action', close.late_ids.ids)[0].decode()
        self.assertIn('Llegadas tarde', html)

    def test_employee_card(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15), skip={date(2026, 10, 7)},
                          late={date(2026, 10, 5): (9, 5)}, check_out={date(2026, 10, 8): (19, 30)})
        other = self._create_employee('Sin novedades')
        self._full_period(date(2026, 10, 1), date(2026, 10, 15), employee=other)
        close = self._close(approve=False)
        line = close.line_ids.filtered(lambda l: l.employee_id == self.employee)
        self.assertEqual((line.late_time_text, line.absence_days, line.review_status), ('1 h 05 min', 1, 'pending'))
        self.assertEqual((line.late_pending_count, line.overtime_pending_count), (1, 1))
        self.assertEqual(len(line.late_ids) + len(line.absence_ids) + len(line.overtime_ids), 3)
        self.assertEqual((line.overtime_text, line.overtime_pending_text), ('2 h 30 min', '2 h 30 min'),
                         "Las horas por revisar también se ven en la tarjeta")
        close.overtime_ids.action_approve()
        self.assertEqual((line.overtime_text, line.overtime_pending_text), ('2 h 30 min', '0'))
        quiet = close.line_ids.filtered(lambda l: l.employee_id == other)
        self.assertEqual(quiet.review_status, 'none')
        with_news = self.env['sv.attendance.close.line'].search(
            [('close_id', '=', close.id), ('review_status', '!=', 'none')])
        self.assertEqual(with_news, line)

    def test_back_to_draft_reopens_unreviewed_overtime(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15),
                          check_out={date(2026, 10, 8): (19, 0), date(2026, 10, 9): (19, 0)})
        close = self._close(approve=False)
        manual = close.overtime_ids.filtered(lambda o: o.date == date(2026, 10, 9))
        manual.action_refuse(note='No autorizada')
        close.action_approve()
        auto = close.overtime_ids - manual
        self.assertEqual((auto.state, auto.auto_refused), ('refused', True))
        close.action_draft()
        self.assertEqual((auto.state, auto.note, auto.auto_refused), ('proposed', False, False),
                         "La que rechazó el cierre vuelve a quedar por revisar")
        self.assertEqual((manual.state, manual.note), ('refused', 'No autorizada'),
                         "La que rechazó RR. HH. se queda como estaba")
        manual.action_reset()
        self.assertEqual((manual.state, manual.note), ('proposed', False), "Revisar de nuevo borra el comentario")

    def test_payslip_late_minutes_only_unjustified_and_approved(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15),
                          late={date(2026, 10, 5): (8, 32), date(2026, 10, 6): (8, 9)})
        close = self._close(approve=False)
        self._justify(close.late_ids.filtered(lambda r: r.date == date(2026, 10, 6)))
        payslip = self._payslip(*PAY)
        self.assertEqual(payslip.sv_late_minutes, 0, "Sin cierre aprobado la nómina no toma minutos")
        close.action_approve()
        payslip.invalidate_recordset(['sv_late_minutes'])
        self.assertEqual(payslip.sv_late_minutes, 32)
        action = payslip.action_sv_view_late_arrivals()
        self.assertEqual(self.env['sv.late.arrival'].search(action['domain']).mapped('date'), [date(2026, 10, 5)])

    def test_unjustify_needs_a_justified_record(self):
        self._punch(date(2026, 10, 5), 8, 30)
        with self.assertRaises(UserError):
            self._late(date(2026, 10, 5)).action_unjustify()

    def test_hourly_leave_in_card_and_unpaid_in_personnel_action(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15), late={date(2026, 10, 5): (9, 5)})
        close = self._close(approve=False)
        line = close.line_ids.filtered(lambda l: l.employee_id == self.employee)
        self.assertEqual(line.display_name, self.employee.name)
        self._justify(close.late_ids, 'Asunto personal', leave_type='sv_rrhh.leave_type_unpaid')
        self.assertEqual(line.leave_text, '1 h 05 min', "Un permiso por horas no cuenta como un día")
        self.assertAlmostEqual(line.leave_days, 65 / 60 / 8, places=2)
        html = self.env['ir.actions.report']._render_qweb_html(
            'sv_asistencia.report_personnel_action_close', line.ids)[0].decode()
        self.assertIn('Sin goce', html)
        self.assertIn('Descuento por permisos sin goce', html)
        # 1:05 de un día de 8 h × 800 / 30 = 3.61
        self.assertIn('3.61', html)

    def test_closes_approved_in_order(self):
        first = self._close(approve=False)
        second = self._close(date(2026, 10, 16), date(2026, 10, 31), approve=False)
        with self.assertRaises(UserError, msg="No se aprueba la 2.ª quincena con la 1.ª en borrador"):
            second.action_approve()
        first.action_approve()
        second.action_approve()
        self.assertEqual((first.state, second.state), ('approved', 'approved'))

    def _set_parameter(self, code, value):
        self.env['sv.rule.parameter.value'].search([('code', '=', code)]).parameter_value = str(value)

    def test_cutoff_close_paid_in_its_half_month(self):
        """Con corte (3 días, misma quincena): asistencia del 13 al 28 de octubre → planilla del 16 al 31."""
        self._set_parameter('sv_attendance_cutoff_days', 3)
        self._set_parameter('sv_attendance_pay_offset', 0)
        self._full_period(date(2026, 10, 13), date(2026, 10, 31), late={date(2026, 10, 20): (8, 30)},
                          check_out={date(2026, 10, 30): (19, 0)})
        close = self._close(date(2026, 10, 13), date(2026, 10, 28))
        self.assertEqual((close.pay_date_from, close.pay_date_to), (date(2026, 10, 16), date(2026, 10, 31)))
        self.assertEqual(close.name, 'Planilla 16-31 octubre 2026')
        payslip = self._payslip(date(2026, 10, 16), date(2026, 10, 31))
        self.assertFalse(payslip.sv_attendance_warning)
        self.assertEqual(self._input(payslip, 'SV_LATE_MINUTES').amount, 30)
        self.assertFalse(self._input(payslip, 'SV_OT_DAY'), "Las horas del 30 son del cierre siguiente")
        # lo del 29 al 31 queda en el cierre siguiente (se abrió solo al aprobar): planilla del 1 al 15 nov
        overtime = self._overtime(date(2026, 10, 30))
        following = self.env['sv.attendance.close'].search([('state', '=', 'draft')])
        self.assertEqual((following.date_from, following.date_to), (date(2026, 10, 29), date(2026, 11, 12)))
        self.assertEqual((overtime.state, overtime.close_id, overtime.quincena),
                         ('proposed', following, '2026-11 · 1.ª quincena'))
        self.assertEqual(self._late(date(2026, 10, 20)).quincena, '2026-10 · 2.ª quincena')

    @freeze_time('2026-11-10')
    def test_default_close_dates(self):
        Close = self.env['sv.attendance.close']
        first = Close.create({})
        self.assertEqual((first.date_from, first.date_to), (date(2026, 11, 1), date(2026, 11, 12)),
                         "Corte propuesto 3 días antes del fin de la quincena")
        self.assertEqual((first.name, first.pay_period, first.carryover_text),
                         ('Planilla 1-15 noviembre 2026', 'Planilla del 1 al 15 de noviembre de 2026',
                          'Lo que pase del 13 al 15 de noviembre entra en el cierre siguiente.'))
        second = Close.create({})
        self.assertEqual((second.date_from, second.date_to, second.name),
                         (date(2026, 11, 13), date(2026, 11, 27), 'Planilla 16-30 noviembre 2026'),
                         "Empieza al día siguiente del corte anterior")
        with self.assertRaises(UserError, msg="No se aprueba antes de que pase la fecha de corte"):
            first.action_approve()
        # si esa quincena pagan el mismo día del fin, RR. HH. mueve el corte
        second.date_to = date(2026, 11, 29)
        self.assertEqual(second.carryover_text, 'Lo que pase el 30 de noviembre entra en el cierre siguiente.')

    def test_native_technical_attendance_ignored(self):
        """La "Gestión de ausencias" nativa crea marcaciones técnicas: no quitan la falta."""
        self._full_period(date(2026, 10, 5), date(2026, 10, 9), skip={date(2026, 10, 7)})
        self.env['hr.attendance'].create({
            'employee_id': self.employee.id,
            'check_in': datetime(2026, 10, 7, 6, 0),
            'check_out': datetime(2026, 10, 7, 6, 0, 1),
            'in_mode': 'technical',
            'out_mode': 'technical',
        })
        self.assertTrue(self._absences().filtered(lambda a: a.date == date(2026, 10, 7)))
        # una salida automática de Odoo no genera horas extra
        attendance = self.env['hr.attendance'].search([
            ('employee_id', '=', self.employee.id), ('check_in', '>=', datetime(2026, 10, 8)),
            ('check_in', '<', datetime(2026, 10, 9))])
        attendance.write({'check_out': datetime(2026, 10, 9, 2, 0), 'out_mode': 'auto_check_out'})
        self.assertFalse(self._overtime(date(2026, 10, 8)))

    def test_next_close_and_reminder(self):
        hr_user = self.env['res.users'].create({
            'name': 'Recursos Humanos', 'login': 'rrhh_asistencia',
            'company_id': self.company.id, 'company_ids': [Command.set(self.company.ids)],
            'groups_id': [Command.set([self.env.ref('base.group_user').id,
                                       self.env.ref('hr_attendance.group_hr_attendance_manager').id])],
        })
        other_manager = hr_user.copy({'name': 'Caja', 'login': 'caja_asistencia'})
        self.company.sv_attendance_approver_ids = hr_user
        self._full_period(date(2026, 10, 1), date(2026, 10, 15))
        close = self._close(approve=False)
        self.assertEqual(close.activity_ids.user_id, hr_user,
                         "Solo el responsable elegido recibe la actividad, no todos los administradores de Asistencias")
        self.assertNotIn(other_manager.partner_id, close.message_partner_ids)
        activity = close.activity_ids.filtered(lambda a: a.user_id == hr_user)
        self.assertEqual(activity.date_deadline, date(2026, 10, 16), "Vence el día después del corte")
        self.assertIn('Planilla 1-15 octubre 2026', activity.summary)
        close.action_approve()
        self.assertFalse(close.activity_ids, "Al aprobar se da por hecha")
        following = self.env['sv.attendance.close'].search([('state', '=', 'draft')])
        self.assertEqual((following.date_from, following.date_to, following.name),
                         (date(2026, 10, 16), date(2026, 10, 28), 'Planilla 16-31 octubre 2026'))
        self.assertTrue(following.activity_ids, "El cierre siguiente también trae su recordatorio")

    def test_close_without_approvers_has_no_activity(self):
        self._full_period(date(2026, 10, 1), date(2026, 10, 15))
        close = self._close(approve=False)
        self.assertFalse(close.activity_ids, "Sin responsables en Ajustes el cierre no avisa a nadie")

    @freeze_time('2026-11-10')
    def test_cron_opens_and_computes_close(self):
        self._full_period(date(2026, 11, 2), date(2026, 11, 9), late={date(2026, 11, 3): (8, 25)})
        self.env['sv.attendance.close']._cron_daily()
        close = self.env['sv.attendance.close'].search([('company_id', '=', self.company.id)])
        self.assertEqual((close.date_from, close.date_to, close.state), (date(2026, 11, 1), date(2026, 11, 12), 'draft'))
        line = close.line_ids.filtered(lambda l: l.employee_id == self.employee)
        self.assertEqual(line.late_minutes, 25, "El cierre abierto se calcula solo")
        self.env['sv.attendance.close']._cron_daily()
        self.assertEqual(self.env['sv.attendance.close'].search_count([('company_id', '=', self.company.id)]), 1,
                         "No abre otro mientras haya uno abierto")
