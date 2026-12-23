"""Cálculo diario de la asistencia: llegadas tarde, faltas, horas extra y horas nocturnas.

Para cada empleado y día compara las marcaciones (hr.attendance) con el turno de ese día
(programado o el del contrato) y guarda el resultado en sv.late.arrival, sv.absence,
sv.overtime y sv.night.shift (horas nocturnas del turno, solo empleados con "Aplicar horas
nocturnas"; la parte nocturna de las horas extra va en sv.overtime). Los días de un cierre de asistencia aprobado o de una nómina confirmada no se
recalculan.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta

from pytz import timezone, utc

from odoo import api, fields, models
from odoo.exceptions import UserError

DEFAULT_TZ = 'America/El_Salvador'


def subtract_intervals(intervals, cuts):
    """Intervalos (inicio, fin) menos los cortes."""
    result = []
    for start, stop in intervals:
        pieces = [(start, stop)]
        for cut_start, cut_stop in cuts:
            next_pieces = []
            for piece_start, piece_stop in pieces:
                if cut_stop <= piece_start or cut_start >= piece_stop:
                    next_pieces.append((piece_start, piece_stop))
                    continue
                if cut_start > piece_start:
                    next_pieces.append((piece_start, cut_start))
                if cut_stop < piece_stop:
                    next_pieces.append((cut_stop, piece_stop))
            pieces = next_pieces
        result.extend(pieces)
    return sorted(result)


def intersect_intervals(intervals, windows):
    """Solapes (inicio, fin) entre los intervalos y las ventanas, ordenados."""
    result = []
    for start, stop in intervals:
        for win_start, win_stop in windows:
            overlap_start, overlap_stop = max(start, win_start), min(stop, win_stop)
            if overlap_stop > overlap_start:
                result.append((overlap_start, overlap_stop))
    return sorted(result)


def total_minutes(intervals):
    return sum((stop - start).total_seconds() for start, stop in intervals) / 60


class SvAttendanceDetail(models.AbstractModel):
    """Base de las llegadas tarde, faltas y horas extra: un registro por empleado y día."""
    _name = 'sv.attendance.detail'
    _inherit = ['mail.thread']
    _description = 'Detalle diario de asistencia'
    _order = 'date desc, employee_id'
    _rec_name = 'employee_id'

    # campos que cambia RR. HH. (bloqueados cuando el día ya está cerrado)
    _sv_user_fields = ()

    employee_id = fields.Many2one(
        'hr.employee', string="Empleado", required=True, index=True, ondelete='cascade', readonly=True)
    department_id = fields.Many2one(related='employee_id.department_id', store=True, string="Departamento")
    job_id = fields.Many2one(related='employee_id.job_id', string="Puesto")
    company_id = fields.Many2one(related='employee_id.company_id', store=True, string="Compañía")
    date = fields.Date(string="Fecha", required=True, index=True, readonly=True)
    quincena = fields.Char(
        string="Quincena", compute='_compute_quincena', store=True, index=True,
        help="Quincena de la planilla en que se paga o descuenta (la del cierre, que tiene fecha de corte).")
    resource_calendar_id = fields.Many2one('resource.calendar', string="Turno", readonly=True)
    close_id = fields.Many2one(
        'sv.attendance.close', string="Cierre", index='btree_not_null', ondelete='set null', readonly=True)
    locked = fields.Boolean(
        string="Cerrado", compute='_compute_locked',
        help="El día está en un cierre de asistencia aprobado o en una nómina confirmada: ya no cambia.")

    @api.depends('date', 'close_id.pay_date_from')
    def _compute_quincena(self):
        """Quincena de la planilla: la del cierre (por la fecha de corte) o, sin cierre, la del calendario."""
        for record in self:
            day = record.close_id.pay_date_from or record.date
            record.quincena = day and '%s · %s quincena' % (day.strftime('%Y-%m'), '1.ª' if day.day <= 15 else '2.ª')

    def _compute_locked(self):
        if not self:
            return
        locked = self.env['sv.attendance.engine']._sv_locked_days(
            self.employee_id, min(self.mapped('date')), max(self.mapped('date')))
        for record in self:
            record.locked = (record.employee_id.id, record.date) in locked

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sv_assign_close()
        return records

    def write(self, vals):
        if set(self._sv_user_fields) & vals.keys() and not self.env.context.get('sv_engine'):
            self._sv_check_not_locked()
        return super().write(vals)

    def _sv_check_not_locked(self):
        locked = self.filtered('locked')
        if locked:
            raise UserError(self.env._(
                "Estos días ya están en un cierre aprobado o en una nómina confirmada y no se pueden "
                "cambiar:\n%s",
                '\n'.join('%s – %s' % (r.employee_id.name, r.date.strftime('%d/%m/%Y')) for r in locked)))

    def _sv_assign_close(self):
        """Vincula cada registro con el cierre de asistencia que cubre su día."""
        if not self:
            return
        closes = self.env['sv.attendance.close'].sudo().search([
            ('company_id', 'in', self.company_id.ids),
            ('date_from', '<=', max(self.mapped('date'))),
            ('date_to', '>=', min(self.mapped('date'))),
        ])
        for record in self:
            close = closes.filtered(lambda c: c.company_id == record.company_id
                                    and c.date_from <= record.date <= c.date_to)[:1]
            if record.close_id != close:
                record.sudo().close_id = close

    # Sincronización desde el cálculo -------------------------------------------------

    def _sv_write_computed(self, values):
        """Escribe solo lo que cambió (el cálculo corre seguido)."""
        current = self.read(list(values), load=False)[0]
        changed = {key: value for key, value in values.items() if current[key] != value}
        if changed:
            self.with_context(sv_engine=True).write(changed)

    @api.model
    def _sv_sync(self, record, values, leave):
        """Aplica el resultado del día. Devuelve (valores a crear o None, registro a borrar)."""
        if values:
            if record:
                record._sv_write_computed(values)
                return None, self.browse()
            return values, self.browse()
        return None, record


class SvAttendanceEngine(models.AbstractModel):
    _name = 'sv.attendance.engine'
    _description = 'Cálculo de asistencia'

    @api.model
    def _sv_locked_days(self, employees, date_from, date_to):
        """(empleado, día) dentro de un cierre de asistencia aprobado o de una nómina confirmada."""
        if not employees or not date_from:
            return set()
        locked = set()

        def add(employee_ids, start, end):
            day = max(start, date_from)
            while day <= min(end, date_to):
                for employee_id in employee_ids:
                    locked.add((employee_id, day))
                day += timedelta(days=1)

        closes = self.env['sv.attendance.close'].sudo().search([
            ('state', '=', 'approved'),
            ('company_id', 'in', employees.company_id.ids),
            ('date_from', '<=', date_to),
            ('date_to', '>=', date_from),
        ])
        for close in closes:
            add(employees.filtered(lambda e: e.company_id == close.company_id).ids, close.date_from, close.date_to)
        slips = self.env['hr.payslip'].sudo().search([
            ('employee_id', 'in', employees.ids),
            ('state', '=', 'done'),
            ('date_from', '<=', date_to),
            ('date_to', '>=', date_from),
        ])
        for slip in slips:
            add(slip.employee_id.ids, slip.date_from, slip.date_to)
        return locked

    @api.model
    def _sv_recompute_ranges(self, ranges):
        """Recalcula una lista de (empleado, desde, hasta), juntando los rangos de cada empleado."""
        by_employee = defaultdict(list)
        for employee, date_from, date_to in ranges:
            if employee and date_from and date_to:
                by_employee[employee].append((date_from, date_to))
        for employee, dates in by_employee.items():
            self._sv_recompute(employee, min(d[0] for d in dates), max(d[1] for d in dates))

    @api.model
    def _sv_recompute(self, employees, date_from, date_to):
        """Vuelve a calcular la asistencia de los empleados entre dos fechas (hasta hoy)."""
        today = fields.Date.context_today(self)
        date_to = min(date_to, today)
        employees = employees.sudo()
        if not employees or date_from > date_to:
            return
        locked = self._sv_locked_days(employees, date_from, date_to)
        Attendance = self.env['hr.attendance'].sudo()
        # las marcaciones técnicas de Odoo ("Gestión de ausencias" de Asistencias) no son marcaciones reales
        attendances = Attendance.search([
            ('employee_id', 'in', employees.ids),
            ('in_mode', '!=', 'technical'),
            ('check_in', '>=', datetime.combine(date_from - timedelta(days=1), time.min)),
            ('check_in', '<=', datetime.combine(date_to + timedelta(days=1), time.max)),
        ])
        # primera marcación de cada empleado: antes de ella no hay faltas (no estaba en el marcador)
        first_punch = dict(Attendance._read_group(
            [('employee_id', 'in', employees.ids), ('in_mode', '!=', 'technical')], ['employee_id'], ['check_in:min']))
        schedules = self.env['sv.employee.schedule'].sudo().search([
            ('employee_id', 'in', employees.ids),
            ('date_from', '<=', date_to),
            ('date_to', '>=', date_from),
        ])
        # permisos aprobados (Ausencias): justifican la llegada tarde o la falta de su día
        leaves = self.env['hr.leave'].sudo().search([
            ('employee_id', 'in', employees.ids),
            ('state', '=', 'validate'),
            ('request_date_from', '<=', date_to),
            ('request_date_to', '>=', date_from),
        ])
        ctx = dict(mail_create_nolog=True, mail_create_nosubscribe=True, sv_engine=True)
        models_by_kind = {
            'late': self.env['sv.late.arrival'].sudo().with_context(**ctx),
            'absence': self.env['sv.absence'].sudo().with_context(**ctx),
            'overtime': self.env['sv.overtime'].sudo().with_context(**ctx),
            'night': self.env['sv.night.shift'].sudo().with_context(**ctx),
        }
        existing = {
            kind: {(r.employee_id.id, r.date): r for r in Model.search([
                ('employee_id', 'in', employees.ids), ('date', '>=', date_from), ('date', '<=', date_to)])}
            for kind, Model in models_by_kind.items()
        }
        to_create = defaultdict(list)
        to_delete = {kind: Model.browse() for kind, Model in models_by_kind.items()}
        for employee in employees:
            employee_attendances = attendances.filtered(lambda a: a.employee_id == employee)
            employee_leaves = leaves.filtered(lambda leave: leave.employee_id == employee)
            first = first_punch.get(employee)
            day = date_from
            while day <= date_to:
                key = (employee.id, day)
                if key not in locked:
                    results = self._sv_compute_day(employee, day, employee_attendances, schedules, first, today)
                    day_leave = employee_leaves.filtered(
                        lambda leave: leave.request_date_from <= day <= leave.request_date_to)[:1]
                    for kind, Model in models_by_kind.items():
                        record = existing[kind].get(key, Model.browse())
                        values, gone = Model._sv_sync(record, results.get(kind), day_leave)
                        if values:
                            to_create[kind].append(dict(values, employee_id=employee.id, date=day))
                        to_delete[kind] |= gone
                day += timedelta(days=1)
        for kind, Model in models_by_kind.items():
            to_delete[kind].unlink()
            if to_create[kind]:
                Model.create(to_create[kind])

    @api.model
    def _sv_compute_day(self, employee, day, attendances, schedules, first_punch, today):
        """{'late': ..., 'absence': ..., 'overtime': ..., 'night': ...} del día (solo lo que hubo)."""
        calendar, rest_day = self.env['sv.employee.schedule']._sv_get_day(employee, day, schedules)
        if not calendar or calendar.flexible_hours:
            return {}
        tz = timezone(calendar.tz or employee.tz or DEFAULT_TZ)
        day_start = tz.localize(datetime.combine(day, time.min))
        day_end = tz.localize(datetime.combine(day + timedelta(days=1), time.min))
        resource = employee.resource_id

        planned = calendar._attendance_intervals_batch(day_start, day_end, resources=resource, tz=tz)
        work = [(start, stop) for start, stop, _r in planned.get(resource.id, []) if stop > start]
        lunches = calendar._attendance_intervals_batch(day_start, day_end, resources=resource, tz=tz, lunch=True)
        lunch = [(start, stop) for start, stop, _r in lunches.get(resource.id, []) if stop > start]
        if rest_day:
            # día de descanso programado: como un día sin turno (sin falta ni llegada tarde; lo trabajado es extra)
            work, lunch = [], []
        leaves, holiday = self._sv_leave_intervals(employee, calendar, day_start, day_end)
        shift_end = max((stop for _start, stop in work), default=None)
        work = subtract_intervals(work, leaves)

        day_attendances = attendances.filtered(
            lambda a: utc.localize(a.check_in).astimezone(tz).date() == day)
        result = {}
        if not day_attendances:
            # falta: día laborable ya terminado, sin marcación, desde que el empleado marca
            if work and day < today and first_punch and day >= utc.localize(first_punch).astimezone(tz).date():
                result['absence'] = {
                    'resource_calendar_id': calendar.id,
                    'scheduled_hours': round(total_minutes(work) / 60, 2),
                }
            return result

        check_ins = [utc.localize(a.check_in) for a in day_attendances]
        first_check_in = min(check_ins)
        if work:
            # minutos enteros, como se muestran: 8:05:40 es 8:05
            before_punch = subtract_intervals(work, [(first_check_in.replace(second=0, microsecond=0), day_end)])
            minutes = round(total_minutes(before_punch))
            if minutes > 0:
                result['late'] = {
                    'resource_calendar_id': calendar.id,
                    'scheduled_start': work[0][0].astimezone(utc).replace(tzinfo=None),
                    'check_in': first_check_in.astimezone(utc).replace(tzinfo=None),
                    'minutes': minutes,
                }

        # tiempo marcado válido: una salida puesta sola al final del día (23:59:59, no marcó la
        # salida) o por la salida automática de Odoo no cuenta.
        attended = []
        for attendance in day_attendances:
            if not attendance.check_out or attendance.out_mode in ('auto_check_out', 'technical'):
                continue
            check_out = utc.localize(attendance.check_out)
            if check_out.astimezone(tz).time() == time(23, 59, 59):
                continue
            attended.append((utc.localize(attendance.check_in), check_out))

        # franja nocturna (solo empleados con "Aplicar horas nocturnas"): [0, fin) y [inicio, 24 + fin)
        applies = employee.sv_apply_night_hours
        night_windows = []
        if applies:
            night = self.env['sv.rule.parameter']._get_parameter_from_code('sv_night_hours', day)
            night_start, night_end = night['start'], night['end']
            if night_end <= night_start:
                night_windows = [(day_start, day_start + timedelta(hours=night_end)),
                                 (day_start + timedelta(hours=night_start), day_start + timedelta(hours=24 + night_end))]
            else:
                night_windows = [(day_start + timedelta(hours=night_start), day_start + timedelta(hours=night_end))]

        # horas nocturnas del turno: lo marcado dentro de la jornada y de la franja nocturna
        # (en asueto todo lo trabajado ya es hora extra tipo asueto)
        if applies and work and not holiday and attended:
            night_minutes = round(total_minutes(intersect_intervals(intersect_intervals(attended, work), night_windows)))
            if night_minutes > 0:
                result['night'] = {
                    'resource_calendar_id': calendar.id,
                    'check_in': min(start for start, _stop in attended).astimezone(utc).replace(tzinfo=None),
                    'check_out': max(stop for _start, stop in attended).astimezone(utc).replace(tzinfo=None),
                    'hours': round(night_minutes / 60, 2),
                }

        # horas extra: solo el tiempo marcado después de la salida del turno (llegar temprano no
        # cuenta); en un día sin turno o en asueto, todo lo trabajado.
        if shift_end and not holiday:
            outside = subtract_intervals(attended, [(day_start, shift_end)])
        else:
            outside = subtract_intervals(attended, lunch)
        minutes = round(total_minutes(outside))
        minimum = self.env['sv.rule.parameter']._get_parameter_from_code('sv_overtime_min_minutes', day)
        if outside and minutes >= minimum:
            night_minutes = min(minutes, round(total_minutes(intersect_intervals(outside, night_windows))))
            result['overtime'] = {
                'resource_calendar_id': calendar.id,
                'kind': 'holiday' if holiday else 'overtime',
                'check_in': min(start for start, _stop in attended).astimezone(utc).replace(tzinfo=None),
                'check_out': max(stop for _start, stop in attended).astimezone(utc).replace(tzinfo=None),
                'proposed_hours': round(minutes / 60, 2),
                'proposed_night_hours': round(night_minutes / 60, 2),
            }
        return result

    @api.model
    def _sv_leave_intervals(self, employee, calendar, start, end):
        """(intervalos, es_asueto): asuetos de la compañía y ausencias del empleado ese día.

        Las ausencias aprobadas (hr.leave) crean sus propios resource.calendar.leaves.
        """
        contract_calendar = employee._get_contracts(
            start.date(), start.date(), states=['open', 'close'])[:1].resource_calendar_id
        leaves = self.env['resource.calendar.leaves'].sudo().search([
            ('company_id', 'in', [employee.company_id.id, False]),
            ('date_from', '<', end.astimezone(utc).replace(tzinfo=None)),
            ('date_to', '>', start.astimezone(utc).replace(tzinfo=None)),
            '|',
            ('resource_id', '=', employee.resource_id.id),
            '&', '&',
            ('resource_id', '=', False),
            ('time_type', '=', 'leave'),
            ('calendar_id', 'in', [False, calendar.id, contract_calendar.id]),
        ])
        intervals = [(utc.localize(leave.date_from), utc.localize(leave.date_to)) for leave in leaves]
        holiday = any(not leave.resource_id for leave in leaves)
        return intervals, holiday

    @api.model
    def _cron_recompute(self, days=7):
        """Cada noche: los últimos días (faltas del día anterior, ausencias aprobadas después...)."""
        today = fields.Date.context_today(self)
        date_from = today - timedelta(days=days)
        employees = self.env['hr.contract'].sudo().search([
            ('state', 'in', ['open', 'close']),
            ('date_start', '<=', today),
            '|', ('date_end', '=', False), ('date_end', '>=', date_from),
        ]).employee_id
        for employee in employees:
            self._sv_recompute(employee, date_from, today)
