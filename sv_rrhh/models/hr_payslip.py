import base64
from datetime import datetime, time

from babel.dates import format_date
from dateutil.relativedelta import relativedelta
from pytz import timezone, utc as pytz_utc

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tools import email_normalize, file_open, float_round

from odoo.addons.sv_rrhh.tools import amount_to_words, format_long_date

# Factor del salario mensual que corresponde a cada período de pago soportado
PERIOD_FACTORS = {
    'monthly': 1.0,
    'semi-monthly': 0.5,
}

# Tabla de ISR del recálculo según el mes en que cierra la nómina
ISR_RECALCULATION_TABLES = {
    6: 'semi-annually',
    12: 'annually',
}

# Códigos de las nóminas ordinarias del mes que el Odoo 14 sumaba en la 2.ª quincena
# (SB, horas, horN, horS, r_comi para el ISSS; más isssl y afpl para la renta). La renta suma también
# el recargo de las vacaciones del mes (OI); la planilla ordinaria no lo tiene
MONTH_ISSS_BASE_CODES = ('BASIC', 'SV_OT_DAY', 'SV_NIGHT_SHIFT', 'SV_HOLIDAY_DAY', 'SV_COMMISSION')
MONTH_ISR_BASE_CODES = MONTH_ISSS_BASE_CODES + ('SV_ISSS', 'SV_PENSION', 'SV_VACATION')

# Orden en que cada regla del Odoo 14 sumaba sus conceptos (SB = BASIC, OI = SV_VACATION,
# horas = SV_OT_DAY, horasn = SV_NIGHT_SHIFT, horasas = SV_HOLIDAY_DAY, comi = SV_COMMISSION)
ISSS_BASE = ('BASIC', 'SV_VACATION', 'SV_OT_DAY', 'SV_NIGHT_SHIFT', 'SV_HOLIDAY_DAY', 'SV_COMMISSION')  # isssl, afpl
EMPLOYER_BASE = ('BASIC', 'SV_VACATION', 'SV_OT_DAY', 'SV_HOLIDAY_DAY', 'SV_NIGHT_SHIFT', 'SV_COMMISSION')  # isssp, affpp
IPSFA_BASE = ISSS_BASE[:-1]  # ipsfa laboral: sin comisiones
IPSFA_EMPLOYER_BASE = EMPLOYER_BASE[:-1]  # IPSFA patronal
ISR_BASE = ('BASIC', 'SV_OT_DAY', 'SV_NIGHT_SHIFT', 'SV_HOLIDAY_DAY', 'SV_ISSS', 'SV_PENSION', 'SV_VACATION',
            'SV_COMMISSION')  # isr
FEES_BASE = ('BASIC', 'SV_VACATION', 'SV_OT_DAY', 'SV_NIGHT_SHIFT', 'SV_HOLIDAY_DAY')  # ISR10
NET_ORDER = ('BASIC', 'SV_VACATION', 'SV_OT_DAY', 'SV_HOLIDAY_DAY', 'SV_NIGHT_SHIFT', 'SV_ISSS', 'SV_PENSION',
             'SV_ISR', 'SV_ISR_RECALC', 'SV_ISR_FEES', 'SV_FSV', 'SV_BANK_LOAN', 'SV_PGR', 'SV_PERSONAL_LOAN',
             'SV_HOUSING', 'SV_HOUSING_TAX', 'SV_OTHER_DED', 'SV_COMMISSION')  # neto


def biggest_round(value):
    """Redondeo a centavos con round() de Python, como las reglas del Odoo 14 de Biggest.

    No es el redondeo comercial de Odoo (float_round): 126.875 da 126.87 porque el número
    guardado en binario está apenas por debajo. Se usa para que cada trabajador reciba
    exactamente lo mismo que con el sistema anterior.
    """
    return round(value, 2)


# Reglas cuyo nombre en el recibo viene de la entrada ingresada (descripción de la línea)
INPUT_NAMED_CODES = ('SV_BANK_LOAN', 'SV_OTHER_DED')

# Columna "Categoría" del recibo de pago (formato Biggest): etiqueta corta por regla y,
# si la regla no está aquí, por categoría. Lo demás muestra el nombre de la categoría.
RECEIPT_RULE_LABELS = {
    'SV_LATE': "Deducción", 'SV_OT_DAY': "Horas", 'SV_NIGHT_SHIFT': "HorasN", 'SV_HOLIDAY_DAY': "HorasAs",
    'SV_VACATION': "Vacaciones", 'SV_COMMISSION': "Comisiones", 'SV_HOUSING': "Viáticos",
    'SV_HOUSING_TAX': "BonoRenta", 'SV_AGUINALDO_BONUS': "Otros Ingresos", 'SV_OTHER_DED': "Descuentos",
}
RECEIPT_CATEGORY_LABELS = {
    'BASIC': "Sueldo", 'SV_ISSS': "ISSS", 'SV_PENSION': "AFP", 'SV_ISR': "Renta",
    'SV_ATTACHMENT': "Bancos", 'DED': "Descuentos", 'SV_NON_TAXABLE': "No gravado",
}


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    # Campo x_observacion de la nómina del Odoo 14: pasa a la Planilla Mensual (observación del ISSS)
    sv_isss_observation = fields.Selection(
        [('05', "05 - Licencia"), ('06', "06 - Incapacidad")], string="Observación ISSS",
        help="Código que se reporta al ISSS en la Planilla Mensual.")

    # -------------------------------------------------------------------------
    # Integración con om_hr_payroll
    # -------------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        # Las nóminas creadas sin pasar por el formulario (p. ej. por código) no tienen
        # contrato ni estructura: se toman del contrato vigente, como hace el formulario.
        for vals in vals_list:
            if not vals.get('contract_id') and vals.get('employee_id') and vals.get('date_from') and vals.get('date_to'):
                employee = self.env['hr.employee'].browse(vals['employee_id'])
                contract_ids = self.get_contract(employee, vals['date_from'], vals['date_to'])
                if contract_ids:
                    vals['contract_id'] = contract_ids[0]
            if not vals.get('struct_id') and vals.get('contract_id'):
                vals['struct_id'] = self.env['hr.contract'].browse(vals['contract_id']).struct_id.id
        return super().create(vals_list)

    def action_send_email(self):
        """Botón "Send E-Mail" de om_hr_payroll: envía ya el recibo de pago al empleado, igual que el botón
        del lote. Ya no abre el asistente de correo de om_hr_payroll (ver _sv_send_receipt_emails)."""
        return self._sv_send_receipt_emails()

    def _sv_receipt_email_from(self, template):
        """Remitente de los recibos por correo, por nómina: el "De" de la plantilla "Nómina: recibo de pago"
        y, si está vacío, el correo de la compañía (el mismo de las facturas de sv_fe). Solo la dirección,
        como en ellas. Nunca el usuario SMTP del servidor (en Brevo es un login, xxx@smtp-brevo.com: Brevo
        acepta el correo pero no lo entrega porque ese remitente no está verificado)."""
        rendered = template._render_field('email_from', self.ids) if template.email_from else {}
        senders = {}
        for slip in self:
            address = email_normalize(rendered.get(slip.id) or '')
            if not address:
                company = slip.company_id or self.env.company
                address = email_normalize(company.email or '')
                if not address:
                    raise UserError(self.env._(
                        "No hay correo de remitente para los recibos: escríbelo en \"De\" de la plantilla "
                        "\"Nómina: recibo de pago\" o en el correo de la compañía %s (Ajustes > Compañías).",
                        company.name))
            senders[slip.id] = address
        return senders

    def _sv_send_receipt_emails(self):
        """Envía a cada empleado su recibo de pago (PDF, plantilla "Nómina: recibo de pago") a su correo de
        trabajo (ficha del empleado; no se usa el correo personal ni el de contactos) y devuelve un aviso
        corto.

        Como Ipcom (sv_rrhh 19.0, _sv_send_boletas) y las facturas de sv_fe: template.send_mail con el
        destinatario y el remitente dados aquí, así el correo va exactamente a esa dirección (no busca ni
        crea contactos; el "Para" de la plantilla no se usa y el "De" sí, ver _sv_receipt_email_from). Un
        recibo sale en el momento; varios quedan en la cola y la cola se dispara ya, para no dejar la pantalla esperando. Antes se
        publicaba un mensaje en la nómina (asistente en modo "comment") y Odoo decidía a quién notificar:
        no mandaba nada, sin avisar, si el correo del empleado era el del usuario que envía (el autor no se
        notifica) o si el empleado tiene usuario con notificaciones "en Odoo"."""
        with_email = self.filtered(lambda s: s.employee_id.work_email)
        missing = (self - with_email).mapped('employee_id.name')
        if not with_email:
            raise UserError(self.env._(
                "El empleado no tiene correo de trabajo en su ficha, no se envió el recibo:\n%s",
                "\n".join(missing)))
        template = self.env.ref('sv_rrhh.mail_template_payslip_receipt')
        email_from = with_email._sv_receipt_email_from(template)
        force_send = len(with_email) == 1
        mails = self.env['mail.mail'].sudo()
        for slip in with_email:
            mails |= mails.browse(template.send_mail(slip.id, force_send=force_send, email_values={
                # Solo la dirección, como las facturas de sv_fe
                'email_to': slip.employee_id.work_email,
                'email_from': email_from[slip.id],
            }))
        if not force_send:
            # La tarea "Correo: Administrador de tareas del correo electrónico" los manda apenas termine
            # esta operación, sin esperar su próxima ejecución
            self.env.ref('mail.ir_cron_mail_scheduler_action').sudo()._trigger()

        # Solo el recibo que salió en el momento puede haber fallado ya (los enviados con éxito se borran)
        failed = mails.exists().filtered(lambda m: m.state in ('exception', 'cancel'))
        employee = with_email.employee_id if force_send else False
        if failed:
            detail = (failed.failure_reason or '').strip().splitlines()[:1]
            reason = self.env._("error del servidor de correo saliente [%s]", detail[0][:200] if detail else failed.state)
            message = self.env._("No se envió el recibo a %(name)s (%(email)s): %(reason)s.",
                                 name=employee.name, email=employee.work_email, reason=reason)
        elif force_send:
            message = self.env._("Recibo enviado a %(name)s (%(email)s).", name=employee.name, email=employee.work_email)
        else:
            message = self.env._("Recibos enviados: %s.", len(with_email))
        if missing:
            message += " " + self.env._("Sin correo de trabajo, no se enviaron: %s.", ", ".join(missing))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._("Recibos por correo"),
                'message': message,
                'type': 'danger' if failed else ('warning' if missing else 'success'),
                'sticky': bool(failed or missing),
            },
        }

    def onchange_employee_id(self, date_from, date_to, employee_id=False, contract_id=False):
        """Generación desde un período: usa la estructura elegida en el período (aguinaldo, Quincena 25...)."""
        res = super().onchange_employee_id(date_from, date_to, employee_id=employee_id, contract_id=contract_id)
        struct = self.env['hr.payroll.structure'].browse(self.env.context.get('sv_struct_id'))
        if struct and res['value'].get('contract_id'):
            res['value']['struct_id'] = struct.id
            if struct.sv_payslip_name:
                employee = self.env['hr.employee'].browse(employee_id)
                res['value']['name'] = "%s - %s" % (struct.sv_payslip_name, employee.name)
        return res

    @api.model
    def get_inputs(self, contracts, date_from, date_to):
        res = super().get_inputs(contracts, date_from, date_to)
        struct = self.env['hr.payroll.structure'].browse(self.env.context.get('sv_struct_id'))
        for contract in contracts:
            if (struct or contract.struct_id) not in self._sv_attachment_structures():
                continue
            res += self._sv_attachment_input_values(contract, date_from, date_to)
        return res

    def _sv_attachment_structures(self):
        """Estructuras que descuentan préstamos y retenciones: la planilla ordinaria y las vacaciones
        pagadas por adelantado (en el Odoo 14 la quincena de vacación también los descontaba)."""
        return (self.env.ref('sv_rrhh.structure_regular', raise_if_not_found=False)
                | self.env.ref('sv_rrhh.structure_vacation', raise_if_not_found=False))

    def _sv_attachment_input_values(self, contract, date_from, date_to):
        attachments = self.env['sv.salary.attachment']._sv_get_payslip_attachments(
            contract.employee_id, date_from, date_to)
        values = []
        for attachment in attachments:
            amount = attachment._sv_amount_for_payslip(date_from)
            if amount <= 0:
                continue
            values.append({
                'name': attachment._sv_line_name(),
                'code': attachment.input_type_id.code,
                'input_type_id': attachment.input_type_id.id,
                'sv_attachment_id': attachment.id,
                'amount': amount,
                'contract_id': contract.id,
            })
        return values

    def _sv_refresh_period_lines(self):
        """Actualiza los días trabajados y las retenciones antes de calcular.

        om_hr_payroll solo los llena al crear la nómina; si después se aprueba una
        ausencia o se registra una retención, el recibo quedaría desactualizado.
        """
        attachment_structures = self._sv_attachment_structures()
        regular = self.env.ref('sv_rrhh.structure_regular', raise_if_not_found=False)
        sick_leave = self.env.ref('sv_rrhh.structure_sick_leave', raise_if_not_found=False)
        for slip in self.filtered(lambda s: s.state in ('draft', 'verify') and s.contract_id):
            if slip.struct_id == regular:
                worked_days = slip._sv_worked_day_values()
            elif slip.struct_id == sick_leave:
                # Los días que paga la planilla de incapacidad, no los días hábiles genéricos de om_hr_payroll
                worked_days = [{
                    'name': self.env._("Días de incapacidad"),
                    'code': 'SV_SICK_DAYS',
                    'sequence': 1,
                    'number_of_days': float_round(slip._sv_sick_days(), precision_digits=2),
                    'number_of_hours': 0.0,
                    'contract_id': slip.contract_id.id,
                }]
            else:
                worked_days = self.get_worked_day_lines(slip.contract_id, slip.date_from, slip.date_to)
            commands = [Command.clear()] + [Command.create(values) for values in worked_days]
            slip.worked_days_line_ids = commands
            attachment_lines = slip.input_line_ids.filtered('sv_attachment_id')
            new_lines = []
            if slip.struct_id in attachment_structures:
                new_lines = slip._sv_attachment_input_values(slip.contract_id, slip.date_from, slip.date_to)
            slip.input_line_ids = ([Command.delete(line.id) for line in attachment_lines]
                                   + [Command.create(values) for values in new_lines])

    def compute_sheet(self):
        for slip in self.filtered(lambda s: not s.contract_id):
            contract_ids = self.get_contract(slip.employee_id, slip.date_from, slip.date_to)
            if contract_ids:
                slip.contract_id = contract_ids[0]
                slip.struct_id = slip.struct_id or slip.contract_id.struct_id
        self._sv_refresh_period_lines()
        res = super().compute_sheet()
        for slip in self:
            names = slip._sv_line_names()
            for line in slip.line_ids:
                name = names.get(line.code)
                if name and name != line.name:
                    line.name = name
        return res

    def _sv_line_names(self):
        """Nombre de las líneas que dependen del empleado o de lo ingresado (result_name en Enterprise)."""
        self.ensure_one()
        names = {}
        afp = self.employee_id.sv_afp_id
        if afp:
            names['SV_PENSION'] = afp.name
            names['SV_PENSION_ER'] = self.env._("%s patronal", afp.name)
        if self._sv_isr_recalculation_table():
            names['SV_ISR_RECALC'] = self._sv_isr_recalculation_label()
        for code in INPUT_NAMED_CODES:
            input_names = self.input_line_ids.filtered(lambda line: line.code == code and line.amount).mapped('name')
            if input_names:
                names[code] = ', '.join(dict.fromkeys(input_names))
        return names

    def _rule_parameter(self, code):
        """Valor del parámetro legal vigente al cierre del período."""
        self.ensure_one()
        return self.env['sv.rule.parameter']._get_parameter_from_code(code, self.date_to)

    def _sv_input_lines(self, code):
        self.ensure_one()
        return self.input_line_ids.filtered(lambda line: line.code == code)

    def _sv_input_amount(self, code):
        return sum(self._sv_input_lines(code).mapped('amount'))

    def _sv_has_input(self, code):
        """Hay una entrada con ese código y monto distinto de cero."""
        return any(self._sv_input_lines(code).mapped('amount'))

    # -------------------------------------------------------------------------
    # Período y salario base
    # -------------------------------------------------------------------------

    def _sv_schedule_pay(self):
        self.ensure_one()
        schedule = self.env.context.get('sv_schedule_pay') or self.contract_id.schedule_pay
        if schedule not in PERIOD_FACTORS:
            raise UserError(self.env._(
                "La planilla de El Salvador solo admite pagos mensuales o quincenales (%(employee)s).",
                employee=self.employee_id.name))
        return schedule

    def _sv_period_factor(self):
        """Fracción del salario mensual que corresponde al período (1 mensual, 0.5 quincenal)."""
        return PERIOD_FACTORS[self._sv_schedule_pay()]

    def _sv_daily_wage(self):
        self.ensure_one()
        return self.contract_id.wage / self._rule_parameter('sv_days_per_month')

    def _sv_hourly_wage(self):
        return self._sv_daily_wage() / self._rule_parameter('sv_hours_per_day')

    def _sv_day_calendar(self, day):
        """Calendario con el que se mide la jornada de ese día (sv_asistencia: el turno programado)."""
        self.ensure_one()
        return self.contract_id.resource_calendar_id

    def _sv_absence_days(self):
        """Días de falta que descuenta la nómina (sv_asistencia: faltas del cierre de asistencia)."""
        self.ensure_one()
        return 0.0

    def _sv_unpaid_leave_days_by_type(self):
        """Días de jornada cubiertos por ausencias no pagadas, por tipo de ausencia.

        Cada día se mide con el calendario real de ese día (el turno programado, si lo hay):
        horas de ausencia entre las horas de la jornada. Una ausencia de día completo cubre
        toda la jornada y una de medio día cuenta 0.5.
        """
        self.ensure_one()
        result = {}
        resource = self.employee_id.resource_id
        for leave in self._sv_period_leaves([('holiday_status_id.unpaid', '=', True)]):
            leave_from = pytz_utc.localize(leave.date_from)
            leave_to = pytz_utc.localize(leave.date_to)
            day = max(leave.request_date_from, self.date_from)
            last = min(leave.request_date_to, self.date_to)
            days = 0.0
            while day <= last:
                calendar = self._sv_day_calendar(day)
                if calendar:
                    tz = timezone(calendar.tz)
                    day_start = tz.localize(datetime.combine(day, time.min))
                    day_end = tz.localize(datetime.combine(day + relativedelta(days=1), time.min))
                    intervals = calendar._attendance_intervals_batch(
                        day_start, day_end, resources=resource, tz=tz)[resource.id]
                    work_hours = sum((stop - start).total_seconds() / 3600 for start, stop, _rec in intervals)
                    if work_hours:
                        if leave.request_unit_hours:
                            covered = 0.0
                            for start, stop, _rec in intervals:
                                overlap = min(stop, leave_to) - max(start, leave_from)
                                covered += max(0.0, overlap.total_seconds() / 3600)
                            days += covered / work_hours
                        elif leave.request_unit_half:
                            days += 0.5
                        else:
                            days += 1.0
                day += relativedelta(days=1)
            if days:
                result[leave.holiday_status_id] = result.get(leave.holiday_status_id, 0.0) + days
        return result

    def _sv_unpaid_days(self):
        """Días de jornada descontados: ausencias no pagadas ('Es no pagada' en el tipo de ausencia)
        más las faltas del cierre de asistencia (sv_asistencia)."""
        self.ensure_one()
        return sum(self._sv_unpaid_leave_days_by_type().values()) + self._sv_absence_days()

    def _sv_contract_days_in_period(self):
        """Días comerciales del período con contrato (15 o 30; menos si el contrato inicia o termina dentro)."""
        self.ensure_one()
        period_days = self._rule_parameter('sv_days_per_month') * self._sv_period_factor()
        contract = self.contract_id
        start = max(self.date_from, contract.date_start or self.date_from)
        end = min(self.date_to, contract.date_end or self.date_to)
        if end < start:
            return 0.0
        if start == self.date_from and end == self.date_to:
            return period_days
        return min(period_days, (end - start).days + 1)

    def _sv_paid_days(self):
        """Días comerciales pagados en el período (máximo 15 o 30).

        Se descuentan los días fuera de contrato, las ausencias no pagadas y todos los días de
        incapacidad: los que paga el ISSS y los primeros que paga la empresa, que van en la planilla
        de incapacidad al 75 % (si la quincena también los pagara, se pagarían dos veces).
        """
        self.ensure_one()
        contract_days = self._sv_contract_days_in_period()
        if not contract_days:
            return 0.0
        sick_days = self._sv_isss_subsidy_days() + self._sv_employer_sick_days()
        return max(0.0, contract_days - self._sv_unpaid_days() - sick_days)

    def _sv_worked_day_values(self):
        """Líneas de "Días trabajados" de la planilla ordinaria: los días que realmente se pagan."""
        self.ensure_one()
        contract = self.contract_id

        def row(sequence, name, code, days):
            return {
                'name': name,
                'code': code,
                'sequence': sequence,
                'number_of_days': float_round(days, precision_digits=2),
                'number_of_hours': 0.0,
                'contract_id': contract.id,
            }

        contract_days = self._sv_contract_days_in_period()
        period_days = self._rule_parameter('sv_days_per_month') * self._sv_period_factor()
        if contract_days < period_days:
            period_name = self.env._("Días con contrato")
        elif self._sv_schedule_pay() == 'monthly':
            period_name = self.env._("Días del mes")
        else:
            period_name = self.env._("Días de la quincena")
        rows = [row(1, period_name, 'SV_PERIOD_DAYS', contract_days)]
        sequence = 2
        absence = row(sequence, self.env._("Faltas (cierre de asistencia)"), 'SV_ABSENCE', -self._sv_absence_days())
        if absence['number_of_days']:
            rows.append(absence)
            sequence += 1
        for leave_type, days in self._sv_unpaid_leave_days_by_type().items():
            line = row(sequence, leave_type.name, leave_type.code or 'SV_UNPAID', -days)
            if line['number_of_days']:
                rows.append(line)
                sequence += 1
        employer = row(sequence, self.env._("Incapacidad (planilla de incapacidad)"), 'SV_SICK_EMPLOYER_DAYS',
                       -self._sv_employer_sick_days())
        if employer['number_of_days']:
            rows.append(employer)
            sequence += 1
        isss = row(sequence, self.env._("Incapacidad (la paga el ISSS)"), 'SV_ISSS_DAYS', -self._sv_isss_subsidy_days())
        if isss['number_of_days']:
            rows.append(isss)
            sequence += 1
        rows.append(row(sequence, self.env._("Días pagados"), 'SV_PAID_DAYS', self._sv_paid_days()))
        return rows

    def _sv_period_leaves(self, domain):
        """Ausencias aprobadas del empleado que se cruzan con el período."""
        self.ensure_one()
        return self.env['hr.leave'].search([
            ('employee_id', '=', self.employee_id.id),
            ('state', '=', 'validate'),
            ('request_date_from', '<=', self.date_to),
            ('request_date_to', '>=', self.date_from),
            *domain,
        ])

    def _sv_isss_subsidy_days(self):
        """Días calendario del período cubiertos por el subsidio del ISSS (no los paga la empresa)."""
        period_days = self._rule_parameter('sv_days_per_month') * self._sv_period_factor()
        days = 0
        for leave in self._sv_period_leaves([('holiday_status_id.sv_isss_subsidy', '=', True)]):
            subsidy_start = leave.request_date_from + relativedelta(days=leave.holiday_status_id.sv_employer_paid_days)
            start = max(subsidy_start, self.date_from)
            end = min(leave.request_date_to, self.date_to)
            if start == self.date_from and end == self.date_to:
                return period_days  # todo el período lo cubre el ISSS
            if end >= start:
                days += (end - start).days + 1
        return min(days, period_days)

    def _sv_employer_sick_days(self):
        """Días calendario del período en los primeros días de una incapacidad, los que paga la empresa
        (campo "Días a cargo del patrono" del tipo de ausencia) en la planilla de incapacidad."""
        self.ensure_one()
        days = 0
        for leave in self._sv_period_leaves([('holiday_status_id.sv_isss_subsidy', '=', True),
                                             ('holiday_status_id.sv_employer_paid_days', '>', 0)]):
            employer_end = leave.request_date_from + relativedelta(
                days=leave.holiday_status_id.sv_employer_paid_days - 1)
            start = max(leave.request_date_from, self.date_from)
            end = min(leave.request_date_to, employer_end, self.date_to)
            if end >= start:
                days += (end - start).days + 1
        return days

    def _sv_sick_days(self):
        """Días de la planilla de incapacidad: la entrada "Días de incapacidad" si se escribió; si no, los
        días que paga la empresa según las incapacidades registradas en Ausencias."""
        self.ensure_one()
        if self._sv_input_lines('SV_SICK_DAYS'):
            return self._sv_input_amount('SV_SICK_DAYS')
        return self._sv_employer_sick_days()

    def _sv_vacation_days(self):
        """Días de vacación del período: entrada manual o ausencias de vacaciones que inician en él."""
        self.ensure_one()
        manual_days = self._sv_input_amount('SV_VACATION_DAYS')
        leaves = self._sv_period_leaves([('holiday_status_id.sv_pays_vacation_premium', '=', True),
                                         ('request_date_from', '>=', self.date_from)])
        return manual_days + sum(leaves.mapped('number_of_days'))

    # Las fórmulas de esta sección y la siguiente copian las reglas del Odoo 14 de Biggest con el
    # mismo orden de operaciones: sin redondear lo que allá no se redondeaba y con biggest_round()
    # donde allá había round(). om_hr_payroll tampoco redondea entre reglas (como hr_payroll 14).

    def _sv_period_salary(self, days):
        """Regla "SB": medio salario; si faltan días, medio salario × días / 15."""
        wage = self.contract_id.wage
        if self._sv_schedule_pay() == 'monthly':
            return wage if days >= 30 else wage * (days / 30)
        half = wage / 2
        return half if days >= 15 else half * (days / 15)

    def _sv_basic_salary(self):
        """Salario básico: "SB" + categories.DED (las llegadas tarde lo rebajan)."""
        return self._sv_period_salary(self._sv_paid_days()) + -self._sv_late_discount()

    def _sv_vacation_salary(self):
        """Salario de los días de vacación que se pagan por adelantado (estructura de vacaciones)."""
        return self._sv_period_salary(self._sv_vacation_days())

    def _sv_sick_leave_pay(self):
        """Regla "SB" de Sueldo Quincenal (incapacidad): medio salario × 75 % × días / 15."""
        days = self._sv_sick_days()
        rate = self._rule_parameter('sv_sick_leave_pay_rate') / 100
        half = self.contract_id.wage / 2
        pay = half if days >= 15 else (half * rate) * (days / 15)
        return pay + -self._sv_late_discount()

    def _sv_hours_amount(self, input_code, factor_key):
        """Reglas "horas", "horN" y "horS": costo hora = salario / 2 / 15 / 8."""
        self.ensure_one()
        hours = self._sv_input_amount(input_code)
        factor = self._rule_parameter('sv_hour_factors')[factor_key]
        cost_hour = ((self.contract_id.wage / 2) / 15) / 8
        amount = (cost_hour * factor) * hours
        # Variantes de Biggest que no redondeaban: horas nocturnas de Producción y de Honorarios,
        # y horas asueto de Honorarios
        fees = self.contract_id.sv_professional_services
        if factor_key == 'night_shift' and (fees or self.employee_id.department_id.sv_unrounded_night_hours):
            return amount
        if factor_key == 'holiday_day' and fees:
            return amount
        return biggest_round(amount)

    def _sv_late_discount(self):
        """Regla "r_late": minutos al valor del minuto (salario / 30 / 8 / 60), sin redondear."""
        salary_minute = ((self.contract_id.wage / 30) / 8) / 60
        total = 0.0
        for line in self._sv_input_lines('SV_LATE_MINUTES'):
            total += line.amount * salary_minute
        return total

    def _sv_vacation_premium(self, days):
        """Regla "Vac": 30 % del salario de los días más los viáticos menos su bono renta."""
        premium_rate = self._rule_parameter('sv_vacation_premium_rate') / 100
        salary = self._sv_period_salary(days)
        allowance = self._sv_monthly_allowance(self.contract_id.sv_housing_allowance)
        if allowance > 0.0:
            return biggest_round((salary + (allowance + -self._sv_allowance_tax(allowance))) * premium_rate)
        return biggest_round(salary * premium_rate)

    def _sv_monthly_allowance(self, amount):
        """Prorratea un monto mensual del contrato al período de pago."""
        return float_round(amount * self._sv_period_factor(), precision_digits=2)

    def _sv_allowance_tax(self, allowance):
        """Regla "BRT" (bono renta): 10 % de los viáticos."""
        return biggest_round(allowance * (self._rule_parameter('sv_allowance_isr_rate') / 100))

    # -------------------------------------------------------------------------
    # Seguridad social e impuesto sobre la renta
    # -------------------------------------------------------------------------

    def _sv_capped_base(self, base, monthly_cap):
        if not monthly_cap:
            return base
        return min(base, monthly_cap * self._sv_period_factor())

    def _sv_isss(self, base, employer=False):
        """Reglas "isssl" (laboral) e "isssp" (patronal).

        Laboral: tope de la quincena; en la 2.ª quincena, el mes completo (tope mensual) menos lo
        retenido en la 1.ª. Patronal: siempre por quincena y sin redondear, como en Biggest.
        """
        params = self._rule_parameter('sv_isss')
        rate = params['employer_rate' if employer else 'employee_rate'] / 100
        cap = params['monthly_cap'] * self._sv_period_factor()
        if employer:
            return (cap if base > cap else base) * rate
        if self._sv_month_adjustment_applies():
            month_base, month_isss = self._sv_month_to_date_totals(MONTH_ISSS_BASE_CODES, ('SV_ISSS',))
            total_base = biggest_round(month_base) + base
            withheld = biggest_round(-month_isss)
            if total_base < params['monthly_cap']:
                return biggest_round(total_base * rate - withheld)
            return biggest_round(params['monthly_cap'] * rate) - withheld
        return biggest_round((cap if base > cap else base) * rate)

    def _sv_pension_base(self, amounts, employer=False):
        """Base de AFP/IPSFA en el orden de la regla de Biggest (IPSFA no incluye comisiones)."""
        ipsfa = self.employee_id.sv_afp_id.regime == 'ipsfa'
        if employer:
            return amounts.sum(*(IPSFA_EMPLOYER_BASE if ipsfa else EMPLOYER_BASE))
        return amounts.sum(*(IPSFA_BASE if ipsfa else ISSS_BASE))

    def _sv_pension_params(self):
        self.ensure_one()
        regime = self.employee_id.sv_afp_id.regime
        return regime and self._rule_parameter('sv_pension')[regime]

    def _sv_pension(self, base, employer=False):
        """Reglas "afpl"/"ipsfa" (laboral, redondeadas) y "affpp" (patronal: AFP sin redondear,
        IPSFA redondeada), con tope por quincena."""
        params = self._sv_pension_params()
        if not params:
            return 0.0
        rate = params['employer_rate' if employer else 'employee_rate'] / 100
        if employer and params.get('employer_rate_senior') and self._sv_is_senior(params['senior_age']):
            rate = params['employer_rate_senior'] / 100
        cap = params['monthly_cap'] and params['monthly_cap'] * self._sv_period_factor()
        capped = base if not cap or base <= cap else cap
        if employer and self.employee_id.sv_afp_id.regime == 'afp':
            return capped * rate
        return biggest_round(capped * rate)

    def _sv_is_senior(self, senior_age):
        """Mujer mayor de 55 o hombre mayor de 60 al inicio del período (AFP patronal reducida)."""
        employee = self.employee_id
        age = senior_age.get(employee.gender)
        if not employee.birthday or age is None:
            return False
        return (self.date_from - employee.birthday).days / 365 > age

    def _sv_insaforp(self, base):
        self.ensure_one()
        if not self.company_id.sv_insaforp_applies:
            return 0.0
        monthly_cap = self._rule_parameter('sv_isss')['monthly_cap']
        rate = self._rule_parameter('sv_insaforp_rate')
        return float_round(self._sv_capped_base(base, monthly_cap) * rate / 100, precision_digits=2)

    def _sv_income_tax(self, taxable_income, table_key=None):
        """Retención de ISR según la tabla del período (o la de recálculo indicada).

        Cada tramo es (hasta, tasa %, cuota fija, sobre el exceso de); el último tramo
        tiene 'hasta' = None.
        """
        table = self._rule_parameter('sv_isr_table')[table_key or self._sv_schedule_pay()]
        for upper_limit, rate, fixed_fee, excess_over in table:
            if upper_limit is None or taxable_income <= upper_limit:
                if not rate:
                    return 0.0
                # Como la regla "isr" de Biggest: round(((renta - exceso) * tasa) + cuota, 2)
                return max(biggest_round(((taxable_income - excess_over) * (rate / 100)) + fixed_fee), 0.0)
        return 0.0

    def _sv_month_adjustment_applies(self):
        """La 2.ª quincena recalcula el ISSS y el ISR sobre todo el mes (como el Odoo 14 de Biggest).

        Aplica a la planilla ordinaria quincenal, a las vacaciones pagadas por adelantado y a la
        incapacidad cuando el período empieza después del día 15: las tres usaban la regla "isssl".
        """
        self.ensure_one()
        structures = (self.env.ref('sv_rrhh.structure_regular'), self.env.ref('sv_rrhh.structure_vacation'),
                      self.env.ref('sv_rrhh.structure_sick_leave'))
        return (self.struct_id in structures
                and self.date_from.day > 15
                and self._sv_schedule_pay() == 'semi-monthly')

    def _sv_month_to_date_slips(self, structures=None):
        """Otras nóminas ordinarias del mismo mes (la 1.ª quincena), sin las canceladas ni reembolsos.

        structures: otras estructuras que también cuentan (la renta del mes suma las vacaciones).
        """
        self.ensure_one()
        structures = structures or self.env.ref('sv_rrhh.structure_regular')
        return self.search([
            ('id', '!=', self.id or 0),
            ('employee_id', '=', self.employee_id.id),
            ('struct_id', 'in', structures.ids),
            ('state', '!=', 'cancel'),
            ('credit_note', '=', False),
            ('date_from', '>=', self.date_from.replace(day=1)),
            ('date_from', '<=', self.date_from + relativedelta(day=31)),
        ])

    def _sv_month_to_date_totals(self, *code_groups, structures=None):
        """Suma de las líneas de las otras nóminas ordinarias del mes, una cifra por grupo de códigos."""
        lines = self._sv_month_to_date_slips(structures).line_ids
        totals = []
        for codes in code_groups:
            total = 0
            for line in lines.filtered(lambda line: line.code in codes):
                total += line.amount  # line.amount, como el Odoo 14 (total multiplica y divide)
            totals.append(total)
        return totals

    def _sv_period_income_tax(self, taxable_income):
        """ISR de la planilla ordinaria.

        Quincenal: solo con la tabla mensual. La 1.ª quincena no retiene; la 2.ª aplica la tabla
        mensual a la renta gravada de todo el mes y resta lo retenido en la 1.ª (si da negativo no se
        retiene nada). Si el contrato termina dentro de la 1.ª quincena (no habrá 2.ª), esa quincena
        aplica la tabla mensual a lo suyo. Pago mensual: la tabla mensual.

        Vacaciones: en la 1.ª quincena retienen con su tabla, como en el Odoo 14. En la 2.ª quincena
        reemplazan a la ordinaria (el empleado no tiene 2.ª ordinaria), así que retienen la renta del
        mes como ella. La renta del mes de la 2.ª quincena (ordinaria o vacaciones) cuenta también las
        vacaciones del mes y lo que retuvieron.
        """
        self.ensure_one()
        vacation = self.env.ref('sv_rrhh.structure_vacation')
        sick_leave = self.env.ref('sv_rrhh.structure_sick_leave')
        if self.struct_id in (vacation | sick_leave) and not (
                self.struct_id == vacation and self._sv_month_adjustment_applies()):
            if self.date_from.day > 15:
                return 0.0  # en el Odoo 14 la incapacidad solo retenía renta en la 1.ª quincena
            return self._sv_income_tax(taxable_income)
        if not self._sv_month_adjustment_applies():
            if (self.struct_id == self.env.ref('sv_rrhh.structure_regular')
                    and self._sv_schedule_pay() == 'semi-monthly'):
                # 1.ª quincena: la renta del mes se retiene completa en la 2.ª
                contract_end = self.contract_id.date_end
                if not contract_end or contract_end > self.date_to:
                    return 0.0
                return self._sv_income_tax(taxable_income, 'monthly')
            return self._sv_income_tax(taxable_income)
        # Regla "isr" de la 2.ª quincena de Biggest: tabla mensual sobre lo de esta quincena más lo de
        # la 1.ª, menos la renta ya retenida; si da negativo no se retiene
        # La regla "isr" de Biggest suma "afpl" de la 1.ª quincena pero no "ipsfa": a quien cotiza
        # al IPSFA no se le resta de la renta lo retenido de IPSFA en la 1.ª quincena
        codes = MONTH_ISR_BASE_CODES
        if self.employee_id.sv_afp_id.regime == 'ipsfa':
            codes = tuple(code for code in codes if code != 'SV_PENSION')
        month_income, month_isr = self._sv_month_to_date_totals(
            codes, ('SV_ISR',), structures=self.env.ref('sv_rrhh.structure_regular') | vacation)
        tax = self._sv_income_tax(taxable_income + month_income, 'monthly')
        if tax + month_isr < 0:
            return 0.0
        return biggest_round(tax + month_isr)

    def _sv_professional_services_tax(self, base):
        """Retención fija de renta por servicios profesionales (honorarios)."""
        rate = self._rule_parameter('sv_professional_services_isr_rate') / 100
        return biggest_round(base * rate)

    def _sv_isr_recalculation_table(self):
        """Tabla de recálculo si la nómina cierra junio o diciembre; False en los demás períodos.

        También False si la regla de recálculo está archivada: entonces retiene la regla ISR normal.
        """
        self.ensure_one()
        if 'SV_ISR_RECALC' not in self.struct_id.rule_ids.mapped('code'):
            return False
        if self.contract_id.sv_professional_services:
            return False
        if self.date_to != self.date_to + relativedelta(day=31):
            return False
        return ISR_RECALCULATION_TABLES.get(self.date_to.month, False)

    def _sv_isr_recalculation_label(self):
        return {
            'semi-annually': self.env._("ISR (recálculo de junio)"),
            'annually': self.env._("ISR (recálculo de diciembre)"),
        }.get(self._sv_isr_recalculation_table(), self.env._("ISR"))

    def _sv_isr_year_to_date(self):
        """(renta gravada, ISR retenido) de las nóminas confirmadas del año anteriores a esta.

        Cuenta la planilla ordinaria y el exceso del aguinaldo sobre el monto exento; la
        indemnización y la Quincena 25 no son renta gravada. Las notas de crédito (reembolsos)
        restan lo que devuelven.
        """
        self.ensure_one()
        slips = self.search([
            ('id', '!=', self.id or 0),
            ('employee_id', '=', self.employee_id.id),
            ('state', '=', 'done'),
            ('date_from', '>=', self.date_to.replace(month=1, day=1)),
            ('date_to', '<=', self.date_to),
        ])

        def total(structure, *codes):
            amount = 0.0
            for slip in slips.filtered(lambda s: s.struct_id == self.env.ref(structure)):
                slip_total = sum(slip.line_ids.filtered(lambda line: line.code in codes).mapped('total'))
                amount += -slip_total if slip.credit_note else slip_total
            return amount

        aguinaldo_exempt = self._rule_parameter('sv_aguinaldo_isr_exempt')
        taxable_income = (total('sv_rrhh.structure_regular', 'GROSS', 'SV_ISSS', 'SV_PENSION')
                          + max(total('sv_rrhh.structure_aguinaldo', 'GROSS') - aguinaldo_exempt, 0.0))
        withheld = -(total('sv_rrhh.structure_regular', 'SV_ISR', 'SV_ISR_RECALC')
                     + total('sv_rrhh.structure_aguinaldo', 'SV_AGUINALDO_ISR'))
        return taxable_income, withheld

    def _sv_isr_recalculation(self, taxable_income):
        """Retención de ISR de la nómina que cierra junio o diciembre (Decreto Ejecutivo N° 10, Art. 1 lit. f).

        Aplica la tabla semestral o anual a la renta gravada acumulada del año (incluida la de otro
        patrono, ingresada como entrada) y resta lo ya retenido. Si la diferencia es negativa no se
        retiene nada: el excedente no se devuelve por planilla sino en la declaración anual.
        """
        self.ensure_one()
        table_key = self._sv_isr_recalculation_table()
        previous_income, withheld = self._sv_isr_year_to_date()
        income = previous_income + taxable_income + self._sv_input_amount('SV_ISR_PRIOR_INCOME')
        withheld += self._sv_input_amount('SV_ISR_PRIOR_TAX')
        # Deducción fija del tramo II para salarios bajos (Art. 29 num. 7 Ley de ISR)
        deduction, income_limit = self._rule_parameter('sv_isr_fixed_deduction')[table_key]
        if income <= income_limit:
            income = max(income - deduction, 0.0)
        tax = self._sv_income_tax(income, table_key)
        return float_round(max(tax - withheld, 0.0), precision_digits=2)

    # -------------------------------------------------------------------------
    # Prestaciones
    # -------------------------------------------------------------------------

    def _sv_service_start_date(self):
        self.ensure_one()
        return self.employee_id._get_first_contract_date() or self.contract_id.date_start

    def _sv_years_of_service(self, reference_date):
        start = self._sv_service_start_date()
        if not start or reference_date < start:
            return 0.0
        return ((reference_date - start).days + 1) / 365.0

    def _sv_contract_days(self, extra_day=0):
        """Días del inicio del contrato al cierre del período ("x_calculo − contract.date_start")."""
        start = self.contract_id.date_start
        return (self.date_to - start).days + extra_day if start else 0

    def _sv_aguinaldo_days(self):
        """Regla "DV": proporcional hasta un año; 15 días con menos de 3 años, 19 hasta 10 y 21 después."""
        years = self._sv_contract_days(extra_day=1) / 365
        (three_years, short_days), (ten_years, mid_days), (_none, long_days) = self._rule_parameter('sv_aguinaldo_days')
        if years <= 1:
            days = short_days * years
        elif years < three_years:
            days = short_days
        elif years <= ten_years:
            days = mid_days
        else:
            days = long_days
        return max(days, 0)

    def _sv_aguinaldo_amount(self, days):
        """Regla "AG": (salario + viáticos + bono renta) / 30 × días, sin redondear."""
        self.ensure_one()
        allowance = self.contract_id.sv_housing_allowance
        base = (self.contract_id.wage + allowance) + -self._sv_allowance_tax(allowance)
        return (base / self._rule_parameter('sv_days_per_month')) * days

    def _sv_aguinaldo_tax(self, aguinaldo):
        """Regla "RA": 10 % de lo que pase del monto exento, sin redondear."""
        exempt = self._rule_parameter('sv_aguinaldo_isr_exempt')
        if aguinaldo <= exempt:
            return 0.0
        return (aguinaldo - exempt) * (self._rule_parameter('sv_aguinaldo_isr_rate') / 100)

    def _sv_quincena25_percentage(self):
        """Regla "r_pap": 1 con un año o más (o "Otorgar Quincena 25 completa"); si no, días / 365."""
        self.ensure_one()
        days = self._sv_contract_days()
        if days / 365 >= 1 or self.employee_id.sv_q25_full:
            return 1
        return round(days / 365, 2)

    def _sv_quincena25_eligible(self):
        """Gana hasta el tope salarial o tiene "Otorgar Quincena 25 completa"."""
        self.ensure_one()
        return (self.contract_id.wage <= self._rule_parameter('sv_quincena25_wage_cap')
                or self.employee_id.sv_q25_full)

    def _sv_departure_date(self):
        self.ensure_one()
        return self.employee_id.departure_date or self.contract_id.date_end or self.date_to

    # Liquidación copiada del Odoo 14 de Biggest (estructura "Indemnizacion"). La fecha de cálculo es la
    # fecha de salida y la de inicio la del primer contrato ("Fecha Inicio" del empleado en Biggest).
    # Diferencias con el Odoo 14: se cuentan el día de ingreso y el de salida, y la antigüedad por retiro
    # usa el salario con el tope de ley (_sv_severance_wage).

    def _sv_severance_service_days(self):
        """Días de antigüedad: de la fecha de inicio a la fecha de salida, contando los dos días
        (regla "tap" del Odoo 14, que no contaba el día de ingreso)."""
        self.ensure_one()
        start = self._sv_service_start_date()
        return (self._sv_departure_date() - start).days + 1 if start else 0

    def _sv_severance_vacation_days(self):
        """Días del último aniversario a la salida, contando los dos días; 0 si tiene "Vacaciones pagadas
        adelantadas" (regla "DVAC"). El aniversario es la fecha del calendario: el Odoo 14 usaba los días
        de antigüedad módulo 365, que suma un día por cada 29 de febrero desde el ingreso."""
        self.ensure_one()
        start = self._sv_service_start_date()
        if self.employee_id.sv_vacation_paid_in_advance or not start:
            return 0
        departure = self._sv_departure_date()
        years = self._sv_severance_years()
        return max((departure - (start + relativedelta(years=years))).days + 1, 0)

    def _sv_severance_years(self):
        """Años de servicio cumplidos a la salida, por aniversarios del calendario (el día de la salida cuenta)."""
        self.ensure_one()
        start = self._sv_service_start_date()
        if not start:
            return 0
        return relativedelta(self._sv_departure_date() + relativedelta(days=1), start).years

    def _sv_severance_aguinaldo_tier_days(self):
        """Días de aguinaldo de un año completo según los años de servicio a la salida (Art. 198 CT):
        15 con menos de 3 años, 19 con menos de 10 y 21 con 10 o más (parámetro sv_aguinaldo_days)."""
        self.ensure_one()
        years = self._sv_severance_years()
        for limit, days in self._rule_parameter('sv_aguinaldo_days'):
            if limit is None or years < limit:
                return days
        return 0

    def _sv_severance_rate(self):
        """Porcentaje del cálculo de indemnización del lote ("Calculo" en Biggest); 1 sin lote."""
        self.ensure_one()
        return self.payslip_run_id.sv_severance_rate if self.payslip_run_id else 1.0

    def _sv_severance_wage(self):
        """Salario de la antigüedad por retiro, con el tope de ley.

        Despido (porcentaje 1 o más): hasta 4 salarios mínimos (Art. 58 CT). Renuncia voluntaria
        (porcentaje menor que 1): hasta 2 (Ley Reguladora de la Prestación Económica por Renuncia
        Voluntaria, Art. 8). El tope mensual es el salario mínimo diario × veces × 30.
        """
        self.ensure_one()
        times = 4 if self._sv_severance_rate() >= 1 else 2
        cap = self._rule_parameter('sv_minimum_wage_daily') * times * 30
        return min(self.contract_id.wage, cap)

    def _sv_severance_minimum(self):
        """Mínimo de la antigüedad por retiro.

        Despido (porcentaje 1 o más): el salario básico de quince días, con el mismo tope de 4 salarios
        mínimos (Art. 58 CT). Renuncia: el mínimo fijo del Odoo 14 de Biggest (parámetro sv_severance_minimum).
        """
        self.ensure_one()
        if self._sv_severance_rate() >= 1:
            return self._sv_severance_wage() / 2
        return self._rule_parameter('sv_severance_minimum')

    def _sv_severance_loan_balance(self):
        """Saldo de los préstamos a empleados abiertos que terminan después de la salida (regla "PI")."""
        self.ensure_one()
        departure = self._sv_departure_date()
        loans = self.employee_id.sv_salary_attachment_ids.filtered(
            lambda a: a.state == 'open' and a.input_type_id.code == 'SV_PERSONAL_LOAN'
            and a.total_amount and (not a.date_end or a.date_end > departure))
        return sum(loans.mapped('remaining_amount'))

    # -------------------------------------------------------------------------
    # Reportes
    # -------------------------------------------------------------------------

    def _sv_receipt_lines(self):
        """Líneas visibles del recibo separadas en (ingresos, descuentos)."""
        self.ensure_one()
        currency = self.company_id.currency_id
        hidden_categories = ('GROSS', 'NET', 'SV_COMPUTATION')
        lines = self.line_ids.filtered(
            lambda line: line.salary_rule_id.appears_on_payslip
            and line.category_id.code not in hidden_categories
            and not currency.is_zero(line.total))
        return lines.filtered(lambda line: line.total > 0), lines.filtered(lambda line: line.total < 0)

    def _sv_receipt_title(self):
        """PLANILLA 2ª QUINCENA OCTUBRE 2026 / PLANILLA MENSUAL OCTUBRE 2026 / AGUINALDO DICIEMBRE 2026"""
        self.ensure_one()
        month = format_date(self.date_to, 'MMMM y', locale='es').upper()
        if self.struct_id != self.env.ref('sv_rrhh.structure_regular'):
            return f"{self.struct_id.name.split(': ', 1)[-1].upper()} {month}"
        if self.contract_id.schedule_pay == 'semi-monthly':
            return f"PLANILLA {'1ª' if self.date_from.day <= 15 else '2ª'} QUINCENA {month}"
        return f"PLANILLA MENSUAL {month}"

    def _sv_receipt_values(self):
        """Datos del recibo de pago con el formato de Biggest (una tabla con ingresos y descuentos)."""
        self.ensure_one()
        income, deductions = self._sv_receipt_lines()
        rows = [{
            'name': line.name,
            'category': RECEIPT_RULE_LABELS.get(line.code)
            or RECEIPT_CATEGORY_LABELS.get(line.category_id.code) or line.category_id.name,
            'income': max(line.total, 0.0),
            'deduction': max(-line.total, 0.0),
        } for line in (income | deductions).sorted(lambda line: (line.sequence, line.id))]
        semi_monthly = self.contract_id.schedule_pay == 'semi-monthly'
        return {
            'title': self._sv_receipt_title(),
            'days': self._sv_slip_days() or False,
            'wage_label': "Sueldo quincenal:" if semi_monthly else "Sueldo mensual:",
            'wage': self.contract_id.wage / 2 if semi_monthly else self.contract_id.wage,
            'rows': rows,
            'total_income': sum(row['income'] for row in rows),
            'total_deduction': sum(row['deduction'] for row in rows),
            'net': self._sv_net_amount(),
            'net_words': amount_to_words(self._sv_net_amount()),
            'generated': fields.Date.context_today(self).strftime('%d-%m-%Y'),
        }

    def _sv_slip_days(self):
        """Días que muestran el recibo y la planilla: pagados, de vacación o de incapacidad."""
        self.ensure_one()
        if self.struct_id == self.env.ref('sv_rrhh.structure_regular'):
            return self._sv_paid_days()
        if self.struct_id == self.env.ref('sv_rrhh.structure_vacation'):
            return self._sv_vacation_days()
        if self.struct_id == self.env.ref('sv_rrhh.structure_sick_leave'):
            return self._sv_sick_days()
        return 0.0

    def _sv_receipt_logo(self):
        """Logo de Biggest en blanco y negro, como en el recibo del Odoo 14 (data URI para wkhtmltopdf)."""
        with file_open('sv_rrhh/static/img/logo_biggest_recibo.png', 'rb') as logo:
            return 'data:image/png;base64,' + base64.b64encode(logo.read()).decode()

    def _sv_receipt_money(self, amount):
        """$1,234.50, como en el recibo de Biggest."""
        return f"${amount:,.2f}"

    def _sv_net_amount(self):
        self.ensure_one()
        return sum(self.line_ids.filtered(lambda line: line.code == 'NET').mapped('total'))

    def _sv_settlement_total(self):
        """Total de la hoja de liquidación: la liquidación de Biggest no tiene neto, así que se suman
        los conceptos que muestra (ingresos menos descuentos)."""
        self.ensure_one()
        income, deductions = self._sv_receipt_lines()
        currency = self.company_id.currency_id
        return currency.round(sum(currency.round(total) for total in (income | deductions).mapped('total')))

    def _sv_amount_to_words(self, amount):
        return amount_to_words(amount)

    def _sv_format_date(self, value):
        return format_long_date(value)
