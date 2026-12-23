from odoo import api, fields, models


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    sv_attendance_close_ids = fields.Many2many(
        'sv.attendance.close', string="Cierres de asistencia", compute='_compute_sv_attendance_close_ids',
        help="Cierres de asistencia que se aplican en el período de este procesamiento (por su quincena de "
             "pago). La nómina ordinaria solo toma las llegadas tarde, faltas, horas extra y otros descuentos "
             "de los cierres aprobados.")
    sv_attendance_close_id = fields.Many2one(
        'sv.attendance.close', string="Cierre de asistencia", compute='_compute_sv_attendance_close_ids',
        help="Cierre de asistencia de la quincena de este procesamiento (vacío si hay más de uno, como en una "
             "planilla mensual).")
    sv_attendance_close_draft = fields.Boolean(compute='_compute_sv_attendance_close_ids')
    sv_uses_attendance = fields.Boolean(compute='_compute_sv_attendance_close_ids')

    @api.depends('date_start', 'date_end', 'company_id', 'sv_struct_id')
    def _compute_sv_attendance_close_ids(self):
        Close = self.env['sv.attendance.close']
        for run in self:
            uses = run._sv_uses_attendance()
            run.sv_uses_attendance = uses
            closes = Close.sudo().search([
                ('company_id', '=', run.company_id.id),
                ('pay_date_from', '>=', run.date_start),
                ('pay_date_to', '<=', run.date_end),
            ]) if uses and run.date_start and run.date_end and run.company_id else Close
            run.sv_attendance_close_ids = closes
            run.sv_attendance_close_id = closes if len(closes) == 1 else Close
            run.sv_attendance_close_draft = any(close.state == 'draft' for close in closes)

    def _sv_uses_attendance(self):
        """Planilla ordinaria: sin estructura (la del contrato) o una estructura con la regla de llegadas tarde."""
        self.ensure_one()
        if not self.sv_struct_id:
            return True
        rule_ids = [rule_id for rule_id, _sequence in self.sv_struct_id.get_all_rules()]
        return 'SV_LATE' in self.env['hr.salary.rule'].browse(rule_ids).mapped('code')
