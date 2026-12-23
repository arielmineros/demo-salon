from datetime import timedelta

from odoo import api, models


class HrAttendance(models.Model):
    _inherit = 'hr.attendance'

    @api.model_create_multi
    def create(self, vals_list):
        attendances = super().create(vals_list)
        attendances._sv_recompute_late_arrivals()
        return attendances

    def write(self, vals):
        ranges = self._sv_late_ranges() if {'employee_id', 'check_in', 'check_out'} & vals.keys() else []
        result = super().write(vals)
        if ranges:
            self.env['sv.attendance.engine']._sv_recompute_ranges(ranges + self._sv_late_ranges())
        return result

    def unlink(self):
        ranges = self._sv_late_ranges()
        result = super().unlink()
        self.env['sv.attendance.engine']._sv_recompute_ranges(ranges)
        return result

    def _sv_late_ranges(self):
        """(empleado, desde, hasta) de cada marcación, con un día de margen por la zona horaria."""
        one_day = timedelta(days=1)
        return [(attendance.employee_id, attendance.check_in.date() - one_day, attendance.check_in.date() + one_day)
                for attendance in self if attendance.employee_id and attendance.check_in]

    def _sv_recompute_late_arrivals(self):
        self.env['sv.attendance.engine']._sv_recompute_ranges(self._sv_late_ranges())
