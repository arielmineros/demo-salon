from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

# Tipos de ausencia genéricos de Odoo 18 que se reemplazan por los de El Salvador
GENERIC_LEAVE_TYPES = [
    'hr_holidays.holiday_status_cl',      # Ausencia pagada
    'hr_holidays.holiday_status_sl',      # Enfermedad
    'hr_holidays.holiday_status_comp',    # Días compensatorios
    'hr_holidays.holiday_status_unpaid',  # Sin pagar
]

# Categorías del reporte de vacaciones, permisos e incapacidades
CATEGORIAS = [
    ('falta', 'Faltas'),
    ('vacacion', 'Vacaciones'),
    ('permiso', 'Permisos'),
    ('incapacidad', 'Incapacidades'),
]


class HrLeaveType(models.Model):
    _inherit = 'hr.leave.type'

    sv_count_calendar_days = fields.Boolean(
        string="Contar días calendario",
        help="La duración incluye fines de semana y asuetos (p. ej. los 15 días de vacaciones del Art. 177 CT).")
    sv_pays_vacation_premium = fields.Boolean(
        string="Paga recargo de vacaciones",
        help="La nómina del período en que inicia la ausencia paga el recargo de vacaciones sobre sus días.")
    sv_isss_subsidy = fields.Boolean(
        string="Subsidio ISSS",
        help="Después de los días a cargo del patrono, el ISSS paga el subsidio y la empresa no paga salario.")
    sv_employer_paid_days = fields.Integer(
        string="Días a cargo del patrono",
        help="Días calendario iniciales de la ausencia que paga la empresa antes del subsidio del ISSS.")
    sv_categoria = fields.Selection(
        CATEGORIAS, string="Categoría en reportes",
        help="Agrupa este tipo en el reporte de vacaciones, permisos e incapacidades.")

    @api.model
    def _sv_archive_generic_leave_types(self):
        self._sv_set_generic_leave_types_active(False)

    @api.model
    def _sv_set_generic_leave_types_active(self, active):
        for xmlid in GENERIC_LEAVE_TYPES:
            leave_type = self.env.ref(xmlid, raise_if_not_found=False)
            if leave_type:
                leave_type.with_context(active_test=False).active = active


class HrLeave(models.Model):
    _inherit = 'hr.leave'

    sv_categoria = fields.Selection(string="Categoría", related='holiday_status_id.sv_categoria', store=True)

    def _get_durations(self, check_leave_type=True, resource_calendar=None):
        result = super()._get_durations(check_leave_type=check_leave_type, resource_calendar=resource_calendar)
        for leave in self.filtered(lambda l: l.holiday_status_id.sv_count_calendar_days
                                   and l.request_date_from and l.request_date_to):
            days = (leave.request_date_to - leave.request_date_from).days + 1
            hours_per_day = (resource_calendar or leave.resource_calendar_id).hours_per_day or 8
            result[leave.id] = (days, days * hours_per_day)
        return result


class HrLeaveAllocation(models.Model):
    _inherit = 'hr.leave.allocation'

    @api.model
    def _sv_cron_vacation_allocations(self):
        """Asigna los días de vacaciones a los empleados que hoy cumplen un año más de servicio."""
        leave_type = self.env.ref('sv_rrhh.leave_type_vacation', raise_if_not_found=False)
        if not leave_type:
            return
        today = fields.Date.context_today(self)
        for employee in self.env['hr.employee'].search([('company_id.partner_id.country_id.code', '=', 'SV')]):
            start = employee._get_first_contract_date()
            if not start:
                continue
            years = relativedelta(today, start).years
            if years < 1 or start + relativedelta(years=years) != today:
                continue
            name = self.env._("Vacaciones %(year)s (año de servicio %(years)s)", year=today.year, years=years)
            if self.search_count([('employee_id', '=', employee.id), ('holiday_status_id', '=', leave_type.id),
                                  ('date_from', '=', today)]):
                continue
            days = self.env['sv.rule.parameter']._get_parameter_from_code('sv_vacation_days', today)
            allocation = self.create({
                'name': name,
                'employee_id': employee.id,
                'holiday_status_id': leave_type.id,
                'allocation_type': 'regular',
                'number_of_days': days,
                'date_from': today,
            })
            allocation.action_approve()
