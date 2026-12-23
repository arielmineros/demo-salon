from odoo import api, models


class HrLeave(models.Model):
    _inherit = 'hr.leave'

    @api.model_create_multi
    def create(self, vals_list):
        leaves = super().create(vals_list)
        leaves._sv_recompute_attendance()
        return leaves

    def write(self, vals):
        watched = {'state', 'employee_id', 'request_date_from', 'request_date_to', 'date_from', 'date_to'}
        ranges = self._sv_attendance_ranges() if watched & vals.keys() else []
        result = super().write(vals)
        if ranges:
            self.env['sv.attendance.engine']._sv_recompute_ranges(ranges + self._sv_attendance_ranges())
        return result

    def unlink(self):
        ranges = self._sv_attendance_ranges()
        result = super().unlink()
        self.env['sv.attendance.engine']._sv_recompute_ranges(ranges)
        return result

    def _validate_leave_request(self):
        # el permiso bloquea el calendario aquí, después de cambiar el estado: se recalcula al final
        result = super()._validate_leave_request()
        self._sv_recompute_attendance()
        return result

    def _sv_attendance_ranges(self):
        """Un permiso aprobado, rechazado o borrado cambia las llegadas tarde y faltas de sus días."""
        return [(leave.employee_id, leave.request_date_from, leave.request_date_to)
                for leave in self if leave.employee_id and leave.request_date_from and leave.request_date_to]

    def _sv_recompute_attendance(self):
        self.env['sv.attendance.engine']._sv_recompute_ranges(self._sv_attendance_ranges())
