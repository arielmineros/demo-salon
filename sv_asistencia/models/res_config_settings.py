from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    sv_attendance_approver_ids = fields.Many2many(
        related='company_id.sv_attendance_approver_ids', readonly=False)
